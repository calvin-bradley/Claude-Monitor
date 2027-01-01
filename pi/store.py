"""What every Claude Code session is doing, shared between threads."""

import threading
import time
from collections import deque
from dataclasses import dataclass

DONE_FOR = 120              # seconds before "done" relaxes into "idle"
STUCK_AFTER = 30 * 60       # working with no news for this long: call it idle
FORGET_AFTER = 6 * 60 * 60  # no news at all for this long: drop the session
PIN_FOR = 20                # how long a session picked with A/B stays up
MAX_SESSIONS = 50

PRIORITY = ("waiting", "error", "working", "background", "done", "idle")

EDIT = {"Edit", "MultiEdit", "Write", "NotebookEdit"}
READ = {"Read", "Grep", "Glob", "LS", "NotebookRead"}
RUN = {"Bash", "PowerShell", "BashOutput", "Monitor"}
ASK = {"AskUserQuestion", "ExitPlanMode"}
NEEDS_YOU = {"permission_prompt", "elicitation_dialog", "elicitation_url_dialog",
             "agent_needs_input"}
ASK_LOST = 5                # seconds without hearing from a request: it's been settled
MAX_ASKS = 20
SAVER_SHOW = 5 * 60         # how long the screensaver runs when asked for


def activity_for(tool):
    if tool in EDIT:
        return "editing"
    if tool in READ:
        return "reading"
    if tool in RUN:
        return "running"
    if tool.startswith("Web") or "browser" in tool.lower() or "chrome" in tool.lower():
        return "online"
    return "thinking"


def request_text(tool):
    """What a permission request is for, short enough for the screen."""
    if tool in RUN:
        return "run a command"
    if tool in EDIT:
        return "edit a file"
    if tool in READ:
        return "read files"
    if tool.startswith("Web"):
        return "look online"
    if tool.startswith("mcp__"):
        server = tool.split("__")[1]
        return f"use {server}" if len(server) <= 14 else "use a connector"
    return f"use {tool[:14]}" if tool else "use a tool"


@dataclass(frozen=True)
class Question:
    text: str
    options: tuple
    place: str = ""             # such as "1/2" when Claude asks several at once


def read_question(data):
    """The question in a request, or None if it can't be answered with a button."""
    def tidy(value, longest):
        return " ".join(str(value).split())[:longest]
    options = data.get("options")
    if not isinstance(options, list) or not 2 <= len(options) <= 4:
        return None
    text, options = tidy(data.get("question") or "", 300), tuple(tidy(o, 80) for o in options)
    return Question(text, options, tidy(data.get("place") or "", 5)) if text and all(options) else None


@dataclass
class Ask:
    session: str
    text: str
    seen: float
    answer: str = ""
    question: Question = None
    more: bool = False          # another question follows straight after
    mark: str = ""              # which tool call it is for, see Get-Mark in send.ps1

    def accepts(self, answer):
        if self.question:
            return answer in [str(i) for i in range(len(self.question.options))]
        return answer in ("allow", "deny")


@dataclass
class Session:
    project: str
    state: str = "idle"
    activity: str = "thinking"
    since: float = 0.0
    heard: float = 0.0


@dataclass(frozen=True)
class View:
    """Everything the screen needs, copied out so drawing never holds the lock."""
    state: str = "none"
    activity: str = "thinking"
    project: str = ""
    detail: str = ""
    elapsed: float = 0.0
    clock: str = ""
    usage: tuple = (None, None)
    ask: str = ""               # id of a request that can be answered from here
    question: Question = None   # if that request is a question
    # set by the buttons (controls.py)
    toast: str = ""
    play: str = ""
    play_elapsed: float = 0.0
    guide: bool = False
    power: str = ""            # "hold" while a shutdown is building up, then "off"
    opened: bool = False        # the question and its options are on screen
    choice: int = -1            # the option waiting to be confirmed
    saver: bool = False         # screensaver: from the store when asked for, else by idling


class Store:
    def __init__(self, clock=time.monotonic):
        self._now = clock
        self._lock = threading.Lock()
        self._answered = threading.Condition(self._lock)
        self._asks = {}
        self._gone = deque(maxlen=100)      # requests settled some other way
        self._sessions = {}
        self._usage = (None, None)
        self._empty_since = clock()
        self._pinned, self._pinned_at = None, 0.0
        self._saver_until = 0.0
        self._heard = clock()

    # ---------------------------------------------------------- from the PC

    def event(self, data):
        """Apply one hook event."""
        kind = str(data.get("event", ""))
        key = str(data.get("session", ""))[:64]
        if not kind or not key:
            return
        tool = str(data.get("tool") or "")
        now = self._now()
        with self._lock:
            if kind != "SessionEnd":            # closing Claude needn't light the screen up
                self._heard = now
            if kind in ("SessionEnd", "Stop", "StopFailure", "Interrupt", "UserPromptSubmit"):
                if not data.get("agent"):
                    self._drop([i for i, a in self._asks.items() if a.session == key])
            elif kind in ("PostToolUse", "PostToolUseFailure") and data.get("mark"):
                # It ran, so it was allowed on the PC, whose script may still be asking
                self._drop([i for i, a in self._asks.items()
                            if (a.session, a.mark) == (key, str(data["mark"]))][:1])
            if kind == "SessionEnd":
                if self._sessions.pop(key, None) and not self._sessions:
                    self._empty_since = now
                return
            s = self._session(key, data, now)
            state, activity = self._next(s, kind, tool, data, now)
            if self._open_asks(key):
                state = "waiting"           # other tools may still be going
            if state != s.state:
                s.since = now
            s.state, s.activity = state, activity

    def _session(self, key, data, now):
        s = self._sessions.get(key)
        if s is None:
            if len(self._sessions) >= MAX_SESSIONS:
                oldest = min(self._sessions, key=lambda k: self._sessions[k].heard)
                del self._sessions[oldest]
            s = self._sessions[key] = Session("", since=now)
        s.heard = now
        if data.get("project") and not (data.get("agent") and s.project):
            s.project = str(data["project"])[:60]
        return s

    # ---------------------------------------------------------- permission requests

    def _drop(self, ask_ids):
        """Forget these, and let the PC know it can stop asking."""
        for ask_id in ask_ids:
            del self._asks[ask_id]
            self._gone.append(ask_id)
        if ask_ids:
            self._answered.notify_all()

    def _open_asks(self, key):
        return [i for i, a in self._asks.items() if a.session == key and not a.answer]

    def _settle(self, key, now):
        """Back to work once nothing is left to answer."""
        s = self._sessions.get(key)
        if s and s.state == "waiting" and not self._open_asks(key):
            s.state, s.since = "working", now

    def ask(self, data):
        """Register a request, or say it is still open. False if it makes no sense."""
        ask_id, key = str(data.get("id", "")), str(data.get("session", ""))[:64]
        tool = str(data.get("tool") or "")
        question = read_question(data) if tool == "AskUserQuestion" else None
        if not 16 <= len(ask_id) <= 64 or not key or (tool in ASK and not question):
            return False
        now = self._now()
        with self._lock:
            self._heard = now
            if ask_id in self._asks:
                self._asks[ask_id].seen = now
                return True
            if ask_id in self._gone:
                return True
            if len(self._asks) >= MAX_ASKS:
                return False
            s = self._session(key, data, now)
            text = f"question {question.place}".strip() if question else request_text(tool)
            self._asks[ask_id] = Ask(key, text, now, question=question,
                                     more=bool(data.get("more")),
                                     mark=str(data.get("mark") or "")[:64])
            if s.state != "waiting":
                s.state, s.since = "waiting", now
        return True

    def wait_answer(self, ask_id, seconds):
        """Wait a moment for a button press.

        Returns "allow" or "deny", the number of the chosen option, "gone" if it was
        settled some other way, or "" for not yet.
        """
        with self._answered:
            self._answered.wait_for(
                lambda: ask_id not in self._asks or self._asks[ask_id].answer, seconds)
            a = self._asks.get(ask_id)
            if a is None:
                return "gone" if ask_id in self._gone else ""
            a.seen = self._now()
            return a.answer

    def answer(self, ask_id, decision):
        now = self._now()
        with self._answered:
            a = self._asks.get(ask_id)
            if a is None or a.answer or not a.accepts(decision):
                return False
            a.answer = decision
            if not a.more:
                self._settle(a.session, now)
            self._answered.notify_all()
            return True

    def end_ask(self, ask_id):
        """The PC stopped waiting for a button, but the question is still open there."""
        with self._lock:
            self._asks.pop(ask_id, None)

    @staticmethod
    def _next(s, kind, tool, data, now):
        busy = s.state in ("working", "waiting")
        if kind == "UserPromptSubmit":
            return "working", "thinking"
        if kind == "PermissionRequest":
            return "waiting", s.activity
        if kind == "Notification":
            if data.get("notification") in NEEDS_YOU:
                return "waiting", s.activity
        elif kind == "PreToolUse":
            if tool in ASK:
                return "waiting", s.activity
            if data.get("agent") and not busy:
                return "background", s.activity
            # Hooks run side by side, so a tool's own "starting" message can land
            # just after its permission request. Don't let it hide the alert.
            if s.state == "waiting" and now - s.since < 2:
                return s.state, s.activity
            return "working", activity_for(tool)
        elif kind in ("PostToolUse", "PostToolUseFailure"):
            # A late one must not wake up a session that has already finished.
            if s.state == "waiting":
                return "working", s.activity
        elif kind == "Stop":
            return ("background" if data.get("background") else "done"), s.activity
        elif kind == "StopFailure":
            return "error", s.activity
        elif kind == "Interrupt":
            return "idle", s.activity
        return s.state, s.activity

    def set_usage(self, five_hour, week):
        def clean(value, old):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return old
            return min(max(float(value), 0.0), 100.0)
        with self._lock:
            self._usage = (clean(five_hour, self._usage[0]), clean(week, self._usage[1]))

    def show_saver(self):
        """Run the screensaver now, whatever the sessions are doing."""
        with self._lock:
            self._saver_until = self._now() + SAVER_SHOW

    def last_news(self):
        """When Claude last did anything. Now, if someone asked to see the screensaver."""
        now = self._now()
        with self._lock:
            return now if now < self._saver_until else self._heard

    # ---------------------------------------------------------- from buttons

    def stop_saver(self):
        with self._lock:
            self._saver_until = 0.0

    def step(self, by):
        """Show the next or previous session for a while. Returns (place, count)."""
        now = self._now()
        with self._lock:
            keys = list(self._sessions)
            if not keys:
                return None
            place = (keys.index(self._current(now)) + by) % len(keys)
            self._pinned, self._pinned_at = keys[place], now
            return place + 1, len(keys)

    def dismiss(self):
        """Clear the alert (or the celebration) on the session being shown."""
        now = self._now()
        with self._lock:
            if self._sessions:
                s = self._sessions[self._current(now)]
                if s.state in ("waiting", "error", "done"):
                    s.state, s.since = "idle", now
                    return True
        return False

    # ---------------------------------------------------------- for the screen

    def _current(self, now):
        if self._pinned in self._sessions and now - self._pinned_at < PIN_FOR:
            return self._pinned
        return min(self._sessions, key=lambda k: (
            PRIORITY.index(self._sessions[k].state), -self._sessions[k].since))

    def _tidy(self, now):
        for ask_id, a in list(self._asks.items()):
            if now - a.seen > ASK_LOST:
                del self._asks[ask_id]
                if not a.answer:                # it must have been settled on the PC
                    self._settle(a.session, now)
        for key, s in list(self._sessions.items()):
            if now - s.heard > FORGET_AFTER:
                del self._sessions[key]
                if not self._sessions:
                    self._empty_since = now
            elif s.state == "done" and now - s.since > DONE_FOR:
                s.state, s.since = "idle", s.since + DONE_FOR
            elif s.state == "working" and now - s.heard > STUCK_AFTER:
                s.state, s.since = "idle", now

    def view(self):
        now = self._now()
        clock = time.strftime("%H:%M")
        with self._lock:
            self._tidy(now)
            saver = now < self._saver_until
            if not self._sessions:
                return View(elapsed=now - self._empty_since, clock=clock, usage=self._usage,
                            project="All quiet", saver=saver)
            key = self._current(now)
            s = self._sessions[key]
            place, count = list(self._sessions).index(key) + 1, len(self._sessions)
            state, activity, project, since = s.state, s.activity, s.project, s.since
            usage = self._usage
            asks = self._open_asks(key) if state == "waiting" else []
            ask = asks[0] if asks else ""
            detail = self._asks[ask].text if ask else ""
            question = self._asks[ask].question if ask else None
        if count > 1 and not ask:
            detail = f"{detail}  {place}/{count}".strip()
        return View(state, activity, project or "Claude Code", detail, now - since,
                    clock, usage, ask, question, saver=saver)
