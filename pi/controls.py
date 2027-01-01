"""What the four buttons do. No hardware in here, so it can all be tested.

Buttons are named by where they are when you look at the screen.

                 tap                 hold
    top left     previous session    pat the critter
    bottom left  next session        give it a snack
    top right    brightness          show the button guide
    bottom right dismiss             dance

Keep holding top right, with the guide up, and the Pi shuts down.

When Claude asks for permission, tapping bottom left denies it and holding bottom
right allows it. When Claude asks a question, any button opens it, a tap picks the
option in that corner and holding that corner confirms it.

After ten quiet minutes the screensaver starts. Any button stops it, and does nothing
else. After an hour with no news from the PC the screen and light go off, until there is
some or a button is pressed.

Saying yes always takes a hold, because one press of a worn or bouncy button can
arrive as several quick taps, but never as a long steady one. Taps happen when the button comes back up, because until then it might
still turn into a hold.
"""

from dataclasses import replace

BRIGHTNESS = (1.0, 0.4, 0.12, 0.0)
HOLD = 0.6                  # seconds before a press counts as a hold
OFF_HOLD = 3.0              # seconds of holding top right that shut the Pi down
BOUNCE = 0.15               # a press this soon after the last one is the same press
ARM = 0.8                   # ignore presses this soon after a request appears
TOAST_FOR, GUIDE_FOR = 1.8, 10.0
PLAY = {"top_left": ("pat", 3.0), "bottom_left": ("snack", 4.0), "bottom_right": ("dance", 4.0)}
CORNERS = ("top_left", "top_right", "bottom_left", "bottom_right")   # option order
SAVER_AFTER = 10 * 60       # seconds of nothing happening before the screensaver
SLEEP_AFTER = 60 * 60       # seconds without news or a button before the screen goes off
OPEN_FOR = 20.0             # seconds an opened question waits before closing again


class Controls:
    def __init__(self, store):
        self.store = store
        self.level = 0
        self._down = {}
        self._let_go = {}
        self._toast, self._toast_until = "", 0.0
        self._play, self._play_at, self._play_until = "", 0.0, 0.0
        self._guide_until = 0.0
        self._off_at = 0.0          # when the hold in progress becomes a shutdown
        self.shutdown = False       # the main loop does the actual shutting down
        self._ask, self._ask_since = "", 0.0
        self._state = "none"
        self._question = None
        self._opened_at, self._open_until, self._choice = 0.0, 0.0, -1
        self._next_until = 0.0
        self._touched, self._saver = 0.0, False
        self._asleep = False        # the screen has gone off by itself

    @property
    def brightness(self):
        return 0.0 if self._asleep else BRIGHTNESS[self.level]

    def button(self, role, pressed, now):
        if pressed or role == "top_right":      # let go, or pressed something else
            self._off_at = 0.0
        self._touched = now
        if pressed:
            if self._asleep:                    # any button wakes the screen, only
                self._asleep = self._saver = False
                if not self.brightness:
                    self.level = 0
            elif not self.brightness:
                self.level = 0
            elif self._saver:                   # any button stops the screensaver, only
                self._saver = False
                self.store.stop_saver()
            elif now < self._guide_until:       # any button closes the guide, only
                self._guide_until = 0.0
            elif now - self._let_go.get(role, -1.0) >= BOUNCE:
                self._down[role] = now
        elif role in self._down:
            since = self._down.pop(role)
            print(f"Button {role} {now - since:.3f}s", flush=True)
            if now - since >= HOLD:
                self._hold(role, since, now)
            else:
                self._tap(role, since, now)
        if not pressed:
            self._let_go[role] = now

    def tick(self, now):
        """Fire holds as soon as they are long enough, and turn the screen off or on."""
        for role, since in list(self._down.items()):
            if now >= since + HOLD:             # same sum as due(), so they agree
                del self._down[role]
                print(f"Button {role} held", flush=True)
                self._hold(role, since, now)
                if role == "top_right" and now < self._guide_until:
                    self._off_at = since + OFF_HOLD     # still down, so it may go on
        if self._off_at and now >= self._off_at:
            self._off_at, self.shutdown = 0.0, True
            print("Shutdown requested", flush=True)
        asleep = not self.shutdown and (
            now - max(self.store.last_news(), self._touched) >= SLEEP_AFTER)
        if asleep != self._asleep:
            self._asleep = asleep
            print(f"Screen {'off: no news' if asleep else 'back on'}", flush=True)

    def shutdown_failed(self, now):
        self.shutdown, self._guide_until = False, 0.0
        self._say("Couldn't shut down", now)

    def _say(self, text, now):
        self._toast, self._toast_until = text, now + TOAST_FOR

    def _tap(self, role, since, now):
        if self._question:
            self._tap_question(role, since, now)
        elif self._ask and role == "bottom_right":
            self._say("Hold to allow", now)
        elif self._ask and role == "bottom_left":
            # Only for a request that was already on screen when the press began
            if since - self._ask_since >= ARM and self.store.answer(self._ask, "deny"):
                self._say("Denied", now)
        elif role in ("top_left", "bottom_left"):
            place = self.store.step(-1 if role == "top_left" else 1)
            if place is None:
                self._say("No sessions open", now)
            elif place[1] == 1:
                self._say("Only one session open", now)
            else:
                self._say(f"Session {place[0]} of {place[1]}", now)
        elif role == "top_right":
            self.level = (self.level + 1) % len(BRIGHTNESS)
            self._say(f"Brightness {self.brightness:.0%}", now)
        else:
            self._say("Dismissed" if self.store.dismiss() else "Nothing to dismiss", now)

    def _tap_question(self, role, since, now):
        if now >= self._open_until:
            if since - self._ask_since < ARM:
                return
            self._opened_at, self._open_until, self._choice = now, now + OPEN_FOR, -1
            return
        option = CORNERS.index(role)
        if since < self._opened_at or option >= len(self._question.options):
            return
        self._open_until = now + OPEN_FOR
        self._choice = option

    def _hold(self, role, since, now):
        if self._question and now < self._open_until:
            chosen = self._choice >= 0 and CORNERS[self._choice] == role
            if chosen and since >= self._opened_at:
                if self.store.answer(self._ask, str(self._choice)):
                    self._say("Answered", now)
                    self._open_until = 0.0
                    self._next_until = now + 5  # go straight to a follow-up question
        elif self._ask and not self._question and role == "bottom_right":
            if since - self._ask_since >= ARM and self.store.answer(self._ask, "allow"):
                self._say("Allowed", now)
        elif role == "top_right":
            self._guide_until = now + GUIDE_FOR
        elif self._state == "waiting":
            self._say("Claude needs you first", now)
        else:
            self._play, seconds = PLAY[role]
            self._play_at, self._play_until = now, now + seconds

    def decorate(self, view, now):
        """Add whatever the buttons have set going to the view being drawn."""
        if view.ask != self._ask:
            self._ask, self._ask_since = view.ask, now
            self._question, self._choice, self._open_until = view.question, -1, 0.0
            if view.ask:
                self._guide_until = self._off_at = 0.0
            if view.question and now < self._next_until:
                self._opened_at, self._open_until = now + ARM, now + OPEN_FOR
        self._state = view.state
        if view.state == "waiting":             # never hide an alert
            self._play_until = 0.0
        playing = now < self._play_until
        quiet = min(view.elapsed, now - self._touched) >= SAVER_AFTER
        self._saver = view.state != "waiting" and not self.shutdown and (
            view.saver or (quiet and view.state in ("idle", "none")))
        return replace(view, toast=self._toast if now < self._toast_until else "",
                       play=self._play if playing else "",
                       play_elapsed=now - self._play_at if playing else 0.0,
                       guide=now < self._guide_until,
                       power="off" if self.shutdown else "hold" if self._off_at else "",
                       opened=bool(self._question) and now < self._open_until,
                       choice=self._choice, saver=self._saver)

    def due(self, now):
        """Seconds until something here changes by itself."""
        times = [t for t in (self._toast_until, self._play_until, self._guide_until,
                               self._open_until, self._off_at) if t > now]
        times += [since + HOLD for since in self._down.values()]
        return max(min(times) - now, 0.0) if times else 60.0
