"""Claude Code desk monitor: listens for news from the PC and runs the display.

    POST /event   a hook event
    POST /usage   usage percentages
    POST /ask     a permission request; waits briefly for a button press
    GET  /stats   frame rate and CPU    (only from the Pi itself)
    GET  /saver   start the screensaver (only from the Pi itself)

Every POST is signed with the shared token, and so are answers to /ask. The token
itself never crosses the network, and nobody else can say "allow".
"""

import hashlib
import hmac
import json
import math
import os
import queue
import secrets
import signal
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = 8787
TOKEN_FILE = Path(__file__).resolve().parent / "token"
MAX_BODY = 16 * 1024
OUTFITS = False             # dress the critter for the time of year
ASK_WAIT = 2.0              # how long one /ask call waits; the PC keeps calling
MAX_WAIT = 1.0              # look at the clock at least this often

LED = {
    "working": (0.0, 0.15, 0.6), "waiting": (1.0, 0.45, 0.0), "done": (0.0, 0.6, 0.1),
    "error": (0.9, 0.0, 0.0), "background": (0.25, 0.0, 0.5), "idle": (0.02, 0.02, 0.03),
    "none": (0.0, 0.0, 0.0),
}


def led_colour(state, elapsed, brightness):
    """Steady colour per state; pulses once a second when it needs you."""
    if not brightness:
        return (0.0, 0.0, 0.0)
    level = 1.0
    if state == "waiting":
        level = 0.55 - 0.45 * math.cos(2 * math.pi * elapsed)
    return tuple(c * level for c in LED[state])


def shut_down():
    """Turn the Pi off. Needs the sudo rule from README.md; says whether it worked."""
    try:
        done = subprocess.run(["sudo", "-n", "/usr/bin/systemctl", "poweroff"],
                              stdin=subprocess.DEVNULL, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as error:
        print(f"Could not shut down: {error}", flush=True)
        return False
    return done.returncode == 0


def read_token():
    """The shared secret. Made once, on first run, and then left alone."""
    try:
        token = TOKEN_FILE.read_text().strip()
    except FileNotFoundError:
        token = secrets.token_urlsafe(24)
        fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(token + "\n")
    if not token:
        raise SystemExit(f"{TOKEN_FILE} is empty. Delete it and start again.")
    return token


def sign(token, *parts):
    """Signature for a message: its parts, one per line."""
    text = b"\n".join(p if isinstance(p, bytes) else p.encode() for p in parts)
    return hmac.new(token.encode(), text, hashlib.sha256).hexdigest()


class Stats:
    """Frame rate, drawing time and CPU use since the last time anyone asked."""

    def __init__(self):
        self._lock = threading.Lock()
        self._reset()

    def _reset(self):
        self.began, self.cpu = time.monotonic(), time.process_time()
        self.frames = self.busy = self.sent = 0
        self.slowest = 0.0

    def frame(self, seconds, areas):
        with self._lock:
            self.frames += 1
            self.busy += seconds
            self.slowest = max(self.slowest, seconds)
            self.sent += sum(w * h * 2 for _, _, w, h in areas)

    def report(self):
        with self._lock:
            wall = max(time.monotonic() - self.began, 1e-6)
            result = {
                "seconds": round(wall, 1),
                "fps": round(self.frames / wall, 1),
                "cpu_percent_of_one_core":
                    round(100 * (time.process_time() - self.cpu) / wall, 1),
                "average_frame_ms": round(1000 * self.busy / max(self.frames, 1), 1),
                "slowest_frame_ms": round(1000 * self.slowest, 1),
                "kb_per_frame": round(self.sent / max(self.frames, 1) / 1024, 1),
            }
            self._reset()
            return result


def make_server(store, token, wake, stats, port=PORT, host=""):
    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def reply(self, code, body=b"", signature=""):
            self.send_response(code)
            if signature:
                self.send_header("X-Sign", signature)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.client_address[0] != "127.0.0.1" or self.path not in ("/stats", "/saver"):
                return self.reply(404)
            if self.path == "/saver":
                store.show_saver()
                wake.set()
                return self.reply(204)
            self.reply(200, json.dumps(stats.report(), indent=2).encode() + b"\n")

        def do_POST(self):
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                return self.reply(411)
            if not 0 <= length <= MAX_BODY:
                return self.reply(413)
            body = self.rfile.read(length)
            given = self.headers.get("X-Sign", "").encode("utf-8", "replace")
            if not hmac.compare_digest(given, sign(token, self.path, body).encode()):
                return self.reply(401)
            try:
                data = json.loads(body)
            except ValueError:
                return self.reply(400)
            if not isinstance(data, dict):
                return self.reply(400)
            if self.path == "/event":
                store.event(data)
            elif self.path == "/usage":
                store.set_usage(data.get("five_hour"), data.get("week"))
            elif self.path == "/ask":
                return self.ask(data)
            else:
                return self.reply(404)
            wake.set()
            self.reply(204)

        def ask(self, data):
            key = str(data.get("id", ""))
            if data.get("end"):
                store.end_ask(key)
                answer = ""
            elif store.ask(data):
                wake.set()
                answer = store.wait_answer(key, ASK_WAIT)
            else:
                return self.reply(400)
            self.reply(200, json.dumps({"decision": answer}).encode(),
                       sign(token, "answer", key, answer))

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    return server


def main():
    from animation import season_for
    from controls import Controls
    from panel import Panel
    from screen import Screen
    from store import Store

    def season():
        return season_for(*time.localtime()[1:3]) if OUTFITS else ""

    store, stats = Store(), Stats()
    wake, stop = threading.Event(), threading.Event()
    presses = queue.SimpleQueue()

    def on_button(role, pressed):
        presses.put((role, pressed, time.monotonic()))
        wake.set()                  # cuts the wait below short, so it feels instant

    def on_signal(*_):
        stop.set()
        wake.set()

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)

    panel = Panel(on_button)
    panel.set_backlight(0)
    began = time.monotonic()
    screen = Screen(season())               # draws and caches every animation frame
    print(f"Animations ready in {time.monotonic() - began:.1f}s", flush=True)

    server = make_server(store, read_token(), wake, stats)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"Listening on port {PORT}", flush=True)

    controls = Controls(store)
    try:
        while not stop.is_set():
            wake.clear()            # before looking, so nothing new is missed
            while not presses.empty():
                controls.button(*presses.get())
            controls.tick(time.monotonic())

            if not controls.brightness:
                panel.set_backlight(0)
                panel.set_led((0, 0, 0))
                wake.wait()         # nothing to draw until a button or some news
                continue

            start = time.monotonic()
            screen.animator.set_season(season())
            # store.view() is a copy: the lock is already released again
            view = controls.decorate(store.view(), start)
            areas, due = screen.update(view, start)
            panel.show(screen.fb, areas)
            panel.set_backlight(controls.brightness)
            panel.set_led(led_colour(view.state, view.elapsed, controls.brightness))
            if controls.shutdown:
                if shut_down():
                    stop.wait(60)       # systemd stops this service on the way down
                    break
                controls.shutdown_failed(time.monotonic())
                continue
            now = time.monotonic()
            if areas:
                stats.frame(now - start, areas)
            wait = min(due - (now - start), controls.due(now), MAX_WAIT)
            wake.wait(max(wait, 0.001))
    finally:
        server.shutdown()
        panel.close()


if __name__ == "__main__":
    main()
