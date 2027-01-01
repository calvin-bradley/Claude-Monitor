"""Checks that run without the Pi:  python -m unittest discover tests"""

import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pi"))

import monitor  # noqa: E402
import panel  # noqa: E402
from animation import CLIPS, HATS, Animator, season_for  # noqa: E402
from controls import SLEEP_AFTER, Controls  # noqa: E402
from saver import SCENE_FOR, SCENES, Saver  # noqa: E402
from screen import DOING, Screen  # noqa: E402
from store import Store  # noqa: E402


class FakeGlass:
    """Stands in for the ST7789: honours the window, then fills it row by row."""

    def __init__(self, flipped=panel.FLIPPED):
        self.flipped = flipped
        self.ram = np.zeros((240, 320), dtype=">u2")

    def show(self, fb, areas):
        for area in areas:
            (x0, y0, x1, y1), data = panel.encode(fb, area, self.flipped)
            assert 0 <= x0 <= x1 < 320 and 0 <= y0 <= y1 < 240
            self.ram[y0:y1 + 1, x0:x1 + 1] = np.frombuffer(data, ">u2").reshape(
                y1 - y0 + 1, x1 - x0 + 1)

    def seen(self):
        """What someone looking at the panel sees, whichever way up it is."""
        return self.ram if self.flipped else self.ram[::-1, ::-1]


ASK = dict(id="0123456789abcdef", session="a", project="a", tool="Bash")


QUESTION = dict(id="question-01234567", session="a", project="a", tool="AskUserQuestion",
                question="Which one?", options=["Red", "Green", "Blue"])


def send(store, event, tool="", session="a", **extra):
    store.event(dict(event=event, tool=tool, session=session, project=session, **extra))


class PanelTest(unittest.TestCase):
    def test_partial_area_lands_in_the_right_place(self):
        fb = np.arange(320 * 240, dtype=np.uint32).astype(np.uint16).reshape(240, 320)
        for flipped in (False, True):
            glass = FakeGlass(flipped)
            glass.show(fb, [(10, 20, 30, 40)])
            expected = np.zeros_like(fb)
            expected[20:60, 10:40] = fb[20:60, 10:40]
            np.testing.assert_array_equal(glass.seen(), expected)

    def test_partial_updates_always_match_the_full_frame(self):
        now = [0.0]
        store, screen, glass = Store(clock=lambda: now[0]), Screen(), FakeGlass()
        controls, roles = Controls(store), ("top_left", "bottom_left", "top_right", "bottom_right")
        story = ["UserPromptSubmit", ("PreToolUse", "Edit"), ("PreToolUse", "Read"),
                 ("PreToolUse", "Bash"), ("PreToolUse", "WebFetch"), "PermissionRequest",
                 "PostToolUse", "StopFailure", "UserPromptSubmit", "Stop", "SessionEnd"]
        for i, step in enumerate(story):
            step = (step,) if isinstance(step, str) else step
            send(store, *step)
            store.set_usage(i * 9, 100 - i * 9)
            if i % 3 != 1:
                store.ask(dict(QUESTION if i % 3 else ASK, id=f"{i:020}"))
            for n in range(90):
                if n % 10 == 0:                 # someone fiddling with the buttons
                    role = roles[(i + n // 10) % 4]
                    controls.button(role, True, now[0] - 1)
                    controls.button(role, False, now[0] - (0.9 if n % 20 else 0))
                view = controls.decorate(store.view(), now[0])
                if not controls.brightness:
                    controls.level = 0
                areas, due = screen.update(view, now[0])
                glass.show(screen.fb, areas)
                np.testing.assert_array_equal(glass.seen(), screen.fb)
                self.assertGreater(due, 0)
                now[0] += min(due, 1.0)


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.store = Store(clock=lambda: self.now)

    def state(self):
        return self.store.view().state

    def test_a_normal_turn(self):
        self.assertEqual(self.state(), "none")
        send(self.store, "SessionStart")
        self.assertEqual(self.state(), "idle")
        send(self.store, "UserPromptSubmit")
        send(self.store, "PreToolUse", "Edit")
        self.assertEqual(self.store.view().activity, "editing")
        send(self.store, "Stop")
        self.assertEqual(self.state(), "done")
        send(self.store, "PostToolUse", "Edit")         # late arrival
        self.assertEqual(self.state(), "done")
        self.now += 121
        self.assertEqual(self.state(), "idle")
        send(self.store, "SessionEnd")
        self.assertEqual(self.state(), "none")

    def test_title_says_what_claude_is_doing(self):
        for tool, title in (("Edit", "Editing"), ("Grep", "Reading"), ("Bash", "Running"),
                            ("WebSearch", "Browsing"), ("Agent", "Thinking")):
            send(self.store, "PreToolUse", tool)
            view = self.store.view()
            self.assertEqual((view.state, DOING[view.activity], view.detail),
                             ("working", title, ""))

    def test_permission_survives_messages_out_of_order(self):
        send(self.store, "UserPromptSubmit")
        send(self.store, "PermissionRequest", "Bash")
        send(self.store, "PreToolUse", "Bash")
        self.assertEqual(self.state(), "waiting")
        send(self.store, "PostToolUse", "Bash")
        self.assertEqual(self.state(), "working")

    def test_background_and_priority(self):
        send(self.store, "Stop", background=1)
        self.assertEqual(self.state(), "background")
        send(self.store, "PermissionRequest", session="b")
        self.assertEqual(self.store.view().project, "b")
        self.store.step(1)
        self.assertEqual(self.store.view().project, "a")
        self.now += 21
        self.assertEqual(self.store.view().project, "b")
        self.store.dismiss()
        self.assertEqual(self.store.view().project, "a")

    def test_bad_usage_is_ignored(self):
        self.store.set_usage(10, 20)
        self.store.set_usage("lots", None)
        self.assertEqual(self.store.view().usage, (10, 20))


class ControlsTest(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.store = Store(clock=lambda: self.now)
        self.controls = Controls(self.store)
        send(self.store, "UserPromptSubmit")

    def look(self, wait=0.0):
        self.now += wait
        return self.controls.decorate(self.store.view(), self.now)

    def press(self, role, seconds=0.1):
        self.controls.button(role, True, self.now)
        self.now += seconds
        self.controls.button(role, False, self.now)
        self.now += 0.2

    def test_a_bouncy_button_cannot_answer(self):
        """One press arriving as many: never enough to say yes to anything."""
        for ask in (ASK, QUESTION):
            for gap in (0.01, 0.05, 0.2):
                this = dict(ask, id=f"{ask['id']}-{gap}")
                self.assertTrue(self.store.ask(this))
                self.look()
                self.look(1)
                for role in ("top_left", "bottom_right"):
                    for _ in range(15):
                        self.controls.button(role, True, self.now)
                        self.now += gap
                        self.controls.button(role, False, self.now)
                        self.now += gap
                        self.controls.tick(self.now)
                        self.store.ask(this)
                        self.look()
                self.assertEqual(self.store.wait_answer(this["id"], 0), "")
                self.store.end_ask(this["id"])

    def test_allow_and_deny(self):
        for role, seconds, expected in (("bottom_right", 0.7, "allow"),
                                        ("bottom_left", 0.1, "deny")):
            ask = dict(ASK, id=ASK["id"] + role)
            self.assertTrue(self.store.ask(ask))
            self.assertEqual(self.look().detail, "run a command")
            self.press(role, seconds)                   # too soon: ignored
            self.assertEqual(self.store.wait_answer(ask["id"], 0), "")
            self.look(1)
            self.press(role, seconds)
            self.assertEqual(self.store.wait_answer(ask["id"], 0), expected)
            self.assertEqual(self.look().state, "working")

    def test_a_tap_never_allows(self):
        self.store.ask(ASK)
        self.look()
        self.look(1)
        self.press("bottom_right")
        self.assertEqual(self.store.wait_answer(ASK["id"], 0), "")
        self.assertEqual(self.look().toast, "Hold to allow")

    def test_waking_the_screen_never_answers(self):
        self.controls.level = 3
        self.store.ask(ASK)
        self.look()
        self.look(1)
        self.press("bottom_right")
        self.assertEqual(self.controls.level, 0)
        self.assertEqual(self.store.wait_answer(ASK["id"], 0), "")

    def test_answered_on_the_pc(self):
        self.store.ask(ASK)
        send(self.store, "PostToolUse", "Read")         # another tool finishing
        self.assertEqual(self.look().state, "waiting")
        self.assertEqual(self.look(6).state, "working") # the hook went away
        self.assertFalse(self.store.answer(ASK["id"], "allow"))

    def test_allowed_on_the_pc_while_its_script_keeps_asking(self):
        ask, other = dict(ASK, mark="one"), dict(ASK, id="another-request-1", mark="two")
        self.store.ask(ask)
        self.store.ask(other)
        send(self.store, "PostToolUse", "Bash", mark="one")
        self.assertEqual(self.look().ask, other["id"])          # that one is still open
        self.assertTrue(self.store.ask(ask))                    # the script asks again
        self.assertEqual(self.store.wait_answer(ask["id"], 0), "gone")
        send(self.store, "PostToolUseFailure", "Bash", mark="two")
        self.assertEqual(self.look().state, "working")
        self.store.ask(other)
        self.assertEqual(self.look().state, "working")

    def test_ending_the_turn_settles_its_requests(self):
        for event, state in (("Stop", "done"), ("Interrupt", "idle"), ("SessionEnd", "none")):
            ask = dict(ASK, id=ASK["id"] + event)
            self.store.ask(ask)
            send(self.store, event)
            self.store.ask(ask)
            self.assertEqual(self.look().state, state)
            self.assertEqual(self.store.wait_answer(ask["id"], 0), "gone")

    def test_an_old_answer_does_not_hide_a_new_alert(self):
        self.store.ask(ASK)
        self.look()
        self.look(1)
        self.press("bottom_right", 1)
        send(self.store, "PermissionRequest", "ExitPlanMode")
        self.assertEqual(self.look(6).state, "waiting")

    def test_only_simple_questions(self):
        for bad in (dict(options=["One"]), dict(options=list("abcde")), dict(options="ab"),
                    dict(question=""), dict(options=["a", " "]), dict(tool="ExitPlanMode")):
            self.assertFalse(self.store.ask(dict(QUESTION, **bad)))

    def reply(self, ask=QUESTION):
        return self.store.wait_answer(ask["id"], 0)

    def test_question_takes_a_tap_a_tap_and_a_hold(self):
        self.assertTrue(self.store.ask(QUESTION))
        self.assertFalse(self.look().opened)
        self.look(1)
        self.press("top_right")
        self.assertTrue(self.look().opened)
        self.assertEqual(self.look().choice, -1)
        self.press("bottom_right")                      # no fourth option
        self.assertEqual(self.look().choice, -1)
        self.press("top_right")
        self.assertEqual(self.look().choice, 1)
        self.press("bottom_left")                       # changed my mind
        self.assertEqual(self.look().choice, 2)
        self.press("bottom_left")
        self.press("top_right", 1)                      # not the one picked
        self.assertEqual(self.reply(), "")
        self.press("bottom_left", 1)
        self.assertEqual(self.reply(), "2")
        self.assertEqual(self.look().state, "working")

    def test_question_closes_by_itself(self):
        self.store.ask(QUESTION)
        self.look()
        self.press("top_left")                          # too soon after it appeared
        self.assertFalse(self.look().opened)
        self.look(1)
        self.press("top_left")
        self.press("top_left")
        self.assertEqual(self.look().choice, 0)
        for _ in range(12):
            self.store.ask(QUESTION)                    # the PC is still there
            self.look(4)
        self.assertFalse(self.look().opened)
        self.assertEqual(self.reply(), "")

    def test_follow_up_question_opens_by_itself(self):
        first, second = dict(QUESTION, more=True), dict(QUESTION, id="question-second-1")
        self.store.ask(first)
        self.look()
        self.look(1)
        for seconds in (0.1, 0.1, 1):
            self.press("top_left", seconds)
        self.assertEqual(self.reply(first), "0")
        self.assertEqual(self.look().state, "waiting")
        self.store.ask(second)
        self.assertTrue(self.look().opened)
        self.press("top_left")                          # one tap too many: ignored
        self.assertEqual(self.look().choice, -1)

    def test_answers_must_fit_the_request(self):
        self.store.ask(QUESTION)
        for wrong in ("allow", "3", "-1", ""):
            self.assertFalse(self.store.answer(QUESTION["id"], wrong))
        self.store.ask(ASK)
        self.assertFalse(self.store.answer(ASK["id"], "0"))

    def test_play_toast_and_guide(self):
        self.controls.button("top_left", True, self.now)
        self.assertAlmostEqual(self.controls.due(self.now), 0.6)
        self.now += 0.6
        self.controls.tick(self.now)
        self.assertEqual(self.look().play, "pat")
        self.controls.button("top_left", False, self.now)
        self.assertEqual(self.look(3.1).play, "")
        self.press("bottom_left")
        self.assertEqual(self.look().toast, "Only one session open")
        self.press("top_right", 1)
        self.assertTrue(self.look().guide)
        self.press("top_left")
        self.assertFalse(self.look().guide)

    def hold_brightness(self, seconds):
        """Hold it down with the main loop running, and don't let go."""
        self.controls.button("top_right", True, self.now)
        for _ in range(round(seconds * 10)):
            self.now += 0.1
            self.controls.tick(self.now)
            self.look()

    def test_a_long_hold_shuts_down(self):
        self.hold_brightness(2.8)
        self.assertEqual((self.look().guide, self.look().power), (True, "hold"))
        self.assertLess(self.controls.due(self.now), 0.3)
        self.controls.button("top_right", False, self.now)
        self.look(1)
        self.press("top_left")                          # close the guide
        self.hold_brightness(3.2)
        self.assertTrue(self.controls.shutdown)
        self.assertEqual(self.look().power, "off")
        self.controls.shutdown_failed(self.now)
        self.assertEqual((self.look().power, self.look().guide), ("", False))
        self.assertEqual(self.look().toast, "Couldn't shut down")

    def test_what_stops_a_shutdown(self):
        for stopper in ("let go", "other button", "request"):
            self.setUp()
            self.hold_brightness(2)
            if stopper == "request":
                self.store.ask(ASK)
                self.look()
            else:
                role = "top_right" if stopper == "let go" else "top_left"
                self.controls.button(role, stopper != "let go", self.now)
            for _ in range(50):
                self.now += 0.1
                self.controls.tick(self.now)
                self.look()
            self.assertFalse(self.controls.shutdown, stopper)
        self.setUp()
        self.press("top_right", 5)                      # only noticed once it was over
        self.controls.tick(self.now)
        self.assertFalse(self.controls.shutdown)
        self.controls.level = 3                         # screen off: only wakes it
        self.hold_brightness(5)
        self.assertFalse(self.controls.shutdown)


class SaverTest(unittest.TestCase):
    def setUp(self):
        self.now = 5000.0
        self.store = Store(clock=lambda: self.now)
        self.controls = Controls(self.store)
        send(self.store, "SessionStart")

    def look(self, wait=0.0):
        self.now += wait
        return self.controls.decorate(self.store.view(), self.now)

    def tap(self, role="top_right"):
        self.controls.button(role, True, self.now)
        self.now += 0.1
        self.controls.button(role, False, self.now)

    def test_starts_after_ten_idle_minutes_and_a_button_only_stops_it(self):
        self.assertFalse(self.look(595).saver)
        self.assertTrue(self.look(6).saver)
        self.tap()
        self.assertEqual((self.look().saver, self.look().toast), (False, ""))
        self.assertEqual(self.controls.brightness, 1.0)
        self.assertFalse(self.look(590).saver)
        self.assertTrue(self.look(11).saver)

    def test_news_stops_it(self):
        for event in ("UserPromptSubmit", "PermissionRequest", "Stop"):
            self.setUp()
            self.assertTrue(self.look(601).saver)
            send(self.store, event)
            self.assertFalse(self.look().saver, event)
        self.setUp()
        send(self.store, "SessionEnd")                  # no sessions counts as quiet too
        self.assertTrue(self.look(601).saver)

    def test_not_while_working_unless_asked_for(self):
        send(self.store, "UserPromptSubmit")
        self.assertFalse(self.look(700).saver)
        self.store.show_saver()
        self.assertTrue(self.look().saver)
        self.store.ask(ASK)                             # an alert still gets through
        self.assertFalse(self.look().saver)
        self.store.answer(ASK["id"], "allow")
        self.assertTrue(self.look().saver)
        self.tap()
        self.assertFalse(self.look().saver)

    def lit(self, wait=0.0):
        self.look(wait)
        self.controls.tick(self.now)
        return self.controls.brightness

    def test_screen_goes_off_after_an_hour_without_news(self):
        for event in ("SessionStart", "UserPromptSubmit", "StopFailure", "PermissionRequest"):
            self.setUp()
            send(self.store, event)                     # whatever it was showing
            self.controls.level = 1
            self.assertEqual(self.lit(SLEEP_AFTER - 1), 0.4, event)
            self.assertEqual(self.lit(2), 0.0, event)
            self.store.set_usage(5, 5)                  # neither of these is Claude at work
            send(self.store, "SessionEnd", session="b")
            self.assertEqual(self.lit(), 0.0, event)
            send(self.store, "SessionStart")            # back as bright as it was
            self.assertEqual(self.lit(), 0.4, event)

    def test_a_request_lights_the_screen_and_keeps_it_lit(self):
        self.assertEqual(self.lit(SLEEP_AFTER), 0.0)
        for _ in range(3):
            self.store.ask(ASK)
            self.assertEqual(self.lit(), 1.0)
            self.assertEqual(self.lit(SLEEP_AFTER - 1), 1.0)

    def test_a_button_lights_the_screen_and_does_nothing_else(self):
        self.controls.level = 2
        self.assertEqual(self.lit(SLEEP_AFTER), 0.0)
        self.tap()
        self.assertEqual(self.lit(), 0.12)
        self.assertEqual((self.look().saver, self.look().toast), (False, ""))
        self.assertEqual(self.lit(SLEEP_AFTER - 1), 0.12)
        self.assertEqual(self.lit(1), 0.0)
        self.controls.button("top_right", True, self.now)   # held: still only wakes it
        for _ in range(50):
            self.lit(0.1)
        self.assertEqual((self.look().guide, self.controls.shutdown), (False, False))

    def test_news_leaves_a_screen_someone_turned_off_alone(self):
        self.controls.level = 3
        self.assertEqual(self.lit(SLEEP_AFTER), 0.0)
        send(self.store, "UserPromptSubmit")
        self.assertEqual(self.lit(), 0.0)
        self.assertEqual(self.lit(SLEEP_AFTER), 0.0)
        self.tap()                                      # one press is enough
        self.assertEqual(self.lit(), 1.0)

    def test_asking_for_the_screensaver_lights_the_screen(self):
        self.assertEqual(self.lit(SLEEP_AFTER), 0.0)
        self.store.show_saver()
        self.assertEqual(self.lit(), 1.0)
        self.assertEqual(self.lit(301), 0.0)

    def test_what_is_sent_matches_what_is_drawn(self):
        screen, glass = Screen(), FakeGlass()
        def draw(wait):
            areas, due = screen.update(self.look(wait), self.now)
            glass.show(screen.fb, areas)
            np.testing.assert_array_equal(glass.seen(), screen.fb)
            self.assertGreater(due, 0)
        draw(0)
        draw(601)
        for _ in range(len(SCENES) + 1):                # into, and through, every scene
            for _ in range(15):
                draw(0.09)
            draw(SCENE_FOR - 1.4)
        self.tap()
        draw(0)
        fresh = Screen()                                # and nothing left behind after
        fresh.update(self.look(), self.now)
        np.testing.assert_array_equal(screen.fb[:62], fresh.fb[:62])

    def test_scenes_hold_up_for_a_long_time(self):
        for scene in Saver(seed=1).scenes:
            for t in [i * 0.37 for i in range(400)] + [86400.0, 86400.0 * 9]:
                cells = scene.frame(t)
                self.assertEqual((cells.shape, cells.dtype), ((120, 160), np.uint16))


class ServerTest(unittest.TestCase):
    def test_token_and_events(self):
        store, wake = Store(), threading.Event()
        server = monitor.make_server(store, "secret", wake, monitor.Stats(), 0, "127.0.0.1")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"

        def post(path, body, token="secret", full=False):
            headers = {"X-Sign": monitor.sign(token, path, body)}
            request = urllib.request.Request(base + path, body, headers)
            try:
                with urllib.request.urlopen(request, timeout=5) as reply:
                    return (json.load(reply), reply.headers["X-Sign"]) if full else reply.status
            except urllib.error.HTTPError as error:
                error.close()
                return error.code

        event = json.dumps({"event": "UserPromptSubmit", "session": "s"}).encode()
        try:
            self.assertEqual(post("/event", event, "wrong"), 401)
            self.assertEqual(store.view().state, "none")
            self.assertEqual(post("/event", event), 204)
            self.assertTrue(wake.is_set())
            self.assertEqual(store.view().state, "working")
            self.assertEqual(post("/event", b"nope"), 400)
            self.assertEqual(post("/event", b"[]"), 400)
            ask = json.dumps(ASK).encode()
            self.assertEqual(post("/ask", ask, "wrong"), 401)
            threading.Timer(0.3, store.answer, (ASK["id"], "allow")).start()
            reply, signature = post("/ask", ask, full=True)
            self.assertEqual(reply, {"decision": "allow"})
            self.assertEqual(signature, monitor.sign("secret", "answer", ASK["id"], "allow"))
            with urllib.request.urlopen(base + "/stats", timeout=3) as reply:
                self.assertIn("fps", json.load(reply))
        finally:
            server.shutdown()
            server.server_close()


class ClipTest(unittest.TestCase):
    def test_every_day_has_an_outfit(self):
        for month in range(1, 13):
            for day in range(1, 32):
                self.assertIn(season_for(month, day), HATS)
        for date, season in (((12, 30), "christmas"), ((12, 31), "newyear"), ((1, 1), "newyear"),
                             ((1, 2), "winter"), ((2, 14), "valentine"), ((2, 15), "winter"),
                             ((3, 1), "spring"), ((10, 31), "halloween"), ((11, 1), "autumn")):
            self.assertEqual(season_for(*date), season)

    def test_outfit_changes_while_running(self):
        animator = Animator("christmas")
        before, _ = animator.frame("idle", "", 5, 0)
        animator.set_season("newyear")
        animator._drawing.join(30)
        animator.frame("idle", "", 5, 1)
        after, _ = animator.frame("idle", "", 5, 2)
        self.assertEqual(animator.season, "newyear")
        self.assertFalse(np.array_equal(before, after))
        np.testing.assert_array_equal(after, Animator("newyear").frame("idle", "", 5, 0)[0])

    def test_every_loop_comes_round_to_its_start(self):
        """No clip should index past its frames however long it runs."""
        clips = Screen().animator.clips
        self.assertEqual(set(clips), set(CLIPS))
        for clip in clips.values():
            for t in (0, 0.01, 59.99, 3600, 86400 * 3):
                clip.at(t)
                self.assertGreater(clip.next_change(t), 0)


if __name__ == "__main__":
    unittest.main()
