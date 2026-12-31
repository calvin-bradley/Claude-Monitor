"""Save an animated GIF of every state, without needing the Pi.

    python tools/preview.py                 all of them, into previews/
    python tools/preview.py waiting done    just these
    python tools/preview.py --sheet         also save a contact sheet of stills

Uses the same store, layout and animation code as the Pi, with made-up sessions
and a pretend clock.
"""

import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pi"))

import store as store_module  # noqa: E402
from animation import HATS  # noqa: E402
from controls import Controls  # noqa: E402
from saver import SCENES, Saver  # noqa: E402
from screen import Screen  # noqa: E402
from store import Store  # noqa: E402

SAVERS = {f"saver_{name}": i for i, name in enumerate(SCENES)}
STEP = 0.08                 # GIF timing works in hundredths of a second


def ev(event, tool="", session="a", project="claude-monitor", **extra):
    return dict(event=event, tool=tool, session=session, project=project, **extra)


PROMPT = ev("UserPromptSubmit")
OTHER = ev("SessionStart", session="b", project="my-website")

ASK = dict(id="preview-request-1", session="a", project="claude-monitor", tool="Bash")
QUESTION = dict(id="preview-question-1", session="a", project="claude-monitor",
                tool="AskUserQuestion", question="What should the buttons do next?",
                options=["On-screen feedback", "Play with the critter",
                         "Approve or deny requests", "Focus timer"])

# Each step is (things to do, seconds to skip unseen, seconds to film). Things to do
# are events, requests, usage numbers, or "tap"/"hold" and which button.
SCRIPTS = {
    "working_editing": [([PROMPT, ev("PreToolUse", "Edit")], 0, 4)],
    "working_reading": [([PROMPT, ev("PreToolUse", "Read")], 0, 4)],
    "working_running": [([PROMPT, ev("PreToolUse", "Bash")], 0, 4)],
    "working_online": [([PROMPT, ev("PreToolUse", "WebSearch")], 0, 4)],
    "working_thinking": [([PROMPT], 0, 4)],
    "waiting": [([OTHER, PROMPT, ev("PermissionRequest", "Bash")], 0, 3)],
    "done": [([PROMPT, ev("Stop")], 0, 8.6)],
    "error": [([PROMPT, ev("StopFailure")], 0, 4)],
    "background": [([PROMPT, ev("Stop", background=2)], 0, 10)],
    # awake, then skip to getting sleepy, then skip to nodding off
    "idle": [([ev("SessionStart")], 0, 6), ([], 54, 8), ([], 112, 6)],
    "no_sessions": [([], 0, 24)],
    "approve": [([PROMPT, ASK], 0, 3), (["hold bottom_right"], 0, 2.5)],
    "question": [([PROMPT, QUESTION], 0, 2.2), (["tap top_left"], 0, 2),
                 (["tap top_right"], 0, 1.6), (["hold top_right"], 0, 2.4)],
    "play_pat": [([PROMPT, ev("PreToolUse", "Edit")], 0, 0.6), (["hold top_left"], 0, 3.4)],
    "play_snack": [([PROMPT, ev("PreToolUse", "Edit")], 0, 0.6),
                   (["hold bottom_left"], 0, 4.4)],
    "play_dance": [([PROMPT, ev("PreToolUse", "Edit")], 0, 0.6),
                   (["hold bottom_right"], 0, 4.4)],
    "buttons": [([PROMPT, OTHER], 0, 1), (["tap bottom_left"], 0, 2.4),
                (["tap top_right"], 0, 2.4), (["hold top_right"], 0, 3)],
    "transitions": [
        ([PROMPT, ev("PreToolUse", "Edit")], 0, 2),
        ([ev("PermissionRequest", "Bash"), (55, 70)], 0, 2.2),
        ([ev("PostToolUse", "Bash"), ev("PreToolUse", "Bash"), (78, 74)], 0, 2.2),
        ([ev("Stop"), (12, 74)], 0, 3.5)],
}


def film(script, season=""):
    """Play a script and return the frames as RGB images."""
    clock = [1000.0]
    store = Store(clock=lambda: clock[0])
    store.set_usage(42, 68)
    screen, controls = Screen(season), Controls(store)
    frames, asks = [], []
    first = True
    for actions, skip, seconds in script:
        for action in actions:
            if isinstance(action, tuple):
                store.set_usage(*action)
            elif isinstance(action, str):
                kind, role = action.split()
                controls.button(role, True, clock[0])
                controls.button(role, False, clock[0] + (1 if kind == "hold" else 0.1))
            elif "id" in action:
                asks.append(action)
                store.ask(action)
            else:
                store.event(action)
        clock[0] += skip
        if first:                                   # start with the bars settled
            screen.update(store.view(), clock[0] - 5)
            first = False
        for _ in range(round(seconds / STEP)):
            for ask in asks:                        # the PC keeps checking in
                store.ask(ask)
            screen.update(controls.decorate(store.view(), clock[0]), clock[0])
            frames.append(to_image(screen.fb))
            clock[0] += STEP
    return frames


def film_saver(which, seconds=7, begin=6.0):
    """One screensaver scene, a little way in."""
    scene = Saver(seed=4).scenes[which]
    return [to_image(scene.frame(begin + i * STEP).repeat(2, axis=0).repeat(2, axis=1))
            for i in range(round(seconds / STEP))]


def to_image(fb):
    r, g, b = (fb >> 11) & 31, (fb >> 5) & 63, fb & 31
    rgb = np.stack([r * 255 // 31, g * 255 // 63, b * 255 // 31], axis=-1)
    return Image.fromarray(rgb.astype(np.uint8))


def save_gif(frames, path, scale):
    # One palette for the whole GIF, taken from frames spread across it, so
    # colours stay put from frame to frame.
    picks = frames[::max(1, len(frames) // 12)]
    strip = Image.new("RGB", (320, 240 * len(picks)))
    for i, frame in enumerate(picks):
        strip.paste(frame, (0, 240 * i))
    palette = strip.quantize(255)
    out = [f.quantize(palette=palette, dither=Image.Dither.NONE)
            .resize((320 * scale, 240 * scale), Image.Resampling.NEAREST) for f in frames]
    out[0].save(path, save_all=True, append_images=out[1:], duration=int(STEP * 1000), loop=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("names", nargs="*", help="which GIFs (default: all)")
    parser.add_argument("--out", type=Path, default=ROOT / "previews")
    parser.add_argument("--season", default="", choices=["", *HATS],
                        help="dress up for a time of year (default: no outfit)")
    parser.add_argument("--scale", type=int, default=2)
    parser.add_argument("--sheet", action="store_true", help="also save sheet.png")
    args = parser.parse_args()
    everything = [*SCRIPTS, *SAVERS]
    unknown = set(args.names) - set(everything)
    if unknown:
        parser.error(f"unknown: {', '.join(sorted(unknown))}. Choose from {', '.join(everything)}")
    store_module.time.strftime = lambda *_: "12:42"  # same clock in every preview
    args.out.mkdir(parents=True, exist_ok=True)
    rows = []
    for name in args.names or everything:
        frames = (film_saver(SAVERS[name]) if name in SAVERS
                  else film(SCRIPTS[name], args.season))
        path = args.out / f"{args.season + '_' if args.season else ''}{name}.gif"
        save_gif(frames, path, args.scale)
        print(f"{path}  {len(frames)} frames  {path.stat().st_size // 1024} KB")
        rows.append([frames[int(i * (len(frames) - 1) / 5)] for i in range(6)])
    if args.sheet:
        sheet = Image.new("RGB", (6 * 324, len(rows) * 244))
        for y, row in enumerate(rows):
            for x, frame in enumerate(row):
                sheet.paste(frame, (x * 324, y * 244))
        sheet.save(args.out / "sheet.png")


if __name__ == "__main__":
    main()
