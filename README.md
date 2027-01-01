# Claude Monitor

A desk monitor for Claude Code: a Raspberry Pi Zero 2 W with a Pimoroni Display
HAT Mini, and a blocky critter that acts out what Claude is doing.

<img src="previews/buddy.jpg" width="640" alt="The finished monitor in a yellow printed case with blue buttons. The screen says Done and the critter is smiling.">

![Editing](previews/working_editing.gif)
![Needs you](previews/waiting.gif)
![Done](previews/done.gif)
![Screensaver](previews/saver_space.gif)

- See what Claude is doing, and when it needs you, from across the room
- Allow, deny and answer questions with the buttons
- Keep an eye on your 5-hour and weekly usage
- Pat the critter, feed it or make it dance

This is a fan project. It isn't made or endorsed by Anthropic.

## What you need

- Raspberry Pi Zero 2 W with a header, a microSD card and a USB power supply
- [Pimoroni Display HAT Mini](https://shop.pimoroni.com/products/display-hat-mini)
- A Windows PC with Claude Code, on the same home network. The scripts in `pc/` are
  PowerShell and have only been used on Windows 11.

- Optional: a 3D printer for the [case and stand](case/README.md)

Then follow [Setup](#setup).

## What's here

| Folder | What's in it |
| --- | --- |
| `pi/` | Runs on the Pi. `monitor.py` is the main loop and web server, `store.py` tracks sessions, `controls.py` is what the buttons do, `screen.py` does the layout, `animation.py` draws the critter, `saver.py` is the screensaver, `panel.py` talks to the hardware. |
| `pc/` | Runs on the PC. Claude Code hooks that report events, and a status line that reports usage. |
| `case/` | 3D print files for the case and stand, and how to put it together. |
| `tools/preview.py` | Saves a GIF of each state without the Pi. |
| `tests/` | Checks that run without the Pi. |

## States

| State | Shown when | LED |
| --- | --- | --- |
| Editing, Reading, Running, Browsing or Thinking | That is what Claude is doing | blue |
| Needs you! | Claude wants permission or an answer | amber, pulsing |
| Done | The turn finished; becomes Idle after 2 minutes | green |
| Error | The turn ended with an API error | red |
| Background | The turn finished but background tasks are still going | purple |
| Idle | Nothing happening; sleepy after 1 minute, asleep after 3 | faint white |
| No sessions | Claude Code isn't open | off |

With several sessions open, the one that most needs attention is shown.

## Buttons

| Where | Tap | Hold |
| --- | --- | --- |
| Top left | Previous session | Pat the critter |
| Bottom left | Next session | Give it a snack |
| Top right | Brightness: 100%, 40%, 12%, off | Show the button guide; keep holding for 3 seconds to shut down |
| Bottom right | Dismiss the alert or celebration | Dance |

A picked session stays up for 20 seconds. When the screen is off, any button turns
it back on. The LED goes off with it.

### Screensaver

After 10 minutes of Idle or No sessions, full-screen animations take over: flying
through space, falling symbols, the northern lights and a bouncing
critter, a minute each. News from Claude or any button stops it; that press does
nothing else. The clock and usage bars are hidden while it runs.

After an hour with no news from Claude, the screen and LED go off. They come back on
when Claude does something, or when you press a button. If you turned the screen off
yourself, only a button brings it back.

Change `SAVER_AFTER` and `SLEEP_AFTER` in `pi/controls.py` for different waits. To see it now, for up
to 5 minutes:

```powershell
ssh $pi "curl -s 127.0.0.1:8787/saver"
```

### Shutting down

Hold top right. The button guide comes up; keep holding until it says "Shutting down",
about 3 seconds in all. Letting go sooner cancels it. Unplug once the green light on
the Pi has stopped blinking. To start it again, unplug it and plug it back in.

This needs permission to turn the Pi off, given once:

```powershell
ssh -t $pi 'echo $USER ALL=\(root\) NOPASSWD: /usr/bin/systemctl poweroff | sudo tee /etc/sudoers.d/claude-monitor-off && sudo chmod 440 /etc/sudoers.d/claude-monitor-off && sudo visudo -c'
```

### Allow and Deny
When Claude asks for permission in the desktop app, the bottom of the screen turns
into **Deny** (tap bottom left) and **Allow** (hold bottom right), and the top says what kind
of thing it wants to do. The normal prompt still appears on the PC, and whichever
answer comes first counts.

- Allow covers that one request only.
- The screen shows the kind of request, not the exact command. Check the PC if in doubt.
- Presses in the first 0.8 seconds are ignored, so a new request can't catch your finger.
- Plans can only be approved on the PC.
- Anyone who can reach the monitor can press Allow.

Saying yes always takes a hold, because one press of a bouncy button can arrive as
several quick taps. Every press is written to the Pi's log.

### Answering questions

When Claude asks a multiple-choice question in the desktop app, the critter jumps for
attention. Press any button to open the question, tap the corner with your answer,
then hold that corner to confirm. It closes by itself after 20 seconds without a press.

Questions where you can pick several answers, or want to type your own, need the PC.
The reply buttons the app adds under a finished message can't be shown here, because
Claude Code doesn't pass them to hooks.

## Outfits

Set `OUTFITS = True` in `pi/monitor.py` and the critter dresses for the time of year.
Preview one with `python tools/preview.py idle --season newyear`.

## Which way up

It is set for USB at the top. For USB at the bottom, set `FLIPPED = False` in
`pi/panel.py`. The buttons move with it.

## Setup

Run these in PowerShell from this folder. The Pi needs Raspberry Pi OS
(Bookworm or later), with Wi-Fi and SSH switched on.

```powershell
$pi = "pi@raspberrypi.local"     # your Pi's username and address
ssh -t $pi "sudo raspi-config nonint do_spi 0 && sudo apt-get update && sudo apt-get install -y python3-pil python3-numpy python3-spidev python3-gpiozero python3-lgpio fonts-dejavu-core && mkdir -p claude-monitor"
ssh -t $pi 'grep -q no_miso /boot/firmware/config.txt || (echo [all]; echo dtoverlay=spi0-2cs,no_miso) | sudo tee -a /boot/firmware/config.txt; sudo reboot'
scp pi\monitor.py pi\controls.py pi\store.py pi\screen.py pi\animation.py pi\saver.py pi\panel.py pi\claude-monitor.service "${pi}:claude-monitor/"
ssh -t $pi 'sed s/USER_NAME/$USER/g claude-monitor/claude-monitor.service | sudo tee /etc/systemd/system/claude-monitor.service >/dev/null && sudo systemctl daemon-reload && sudo systemctl enable claude-monitor && sudo systemctl restart claude-monitor'
powershell -ExecutionPolicy Bypass -File pc\install.ps1 -Pi $pi
```

The second `ssh` line restarts the Pi, so give it a minute before carrying on. It
frees GPIO 9: the HAT uses that pin to tell the screen commands from pixels, but
SPI reserves it by default and newer Raspberry Pi kernels won't share it.

The last one backs up `~\.claude\settings.json`, then adds the hooks and status
line. Restart Claude Code afterwards. Run it again without `-Pi` after moving this
folder or updating the scripts. `pc\install.ps1 -Remove` undoes it.

The usage bars come from the status line when you use Claude Code in a terminal.
The desktop app has no status line, so there `pc\usage.ps1` asks Claude Code's own
`/usage` command every 5 minutes while Claude is busy. It needs one sign-in:

```powershell
powershell -ExecutionPolicy Bypass -File pc\usage.ps1 -SignIn
```

To update the Pi later, repeat the `scp` line with just the files that changed,
then:

```powershell
ssh -t $pi "sudo systemctl restart claude-monitor"
```

## Checking speed

Resets the counters, waits a minute, then reports the frame rate and CPU:

```powershell
ssh $pi "curl -s 127.0.0.1:8787/stats >/dev/null; sleep 60; curl -s 127.0.0.1:8787/stats"
```

## Previews

Needs Python with Pillow and numpy.

    python tools/preview.py
    python tools/preview.py waiting done --scale 3

## Tests

    python -m unittest discover tests

## What gets sent

The PC sends the Pi the event name, tool name, session id, project folder name
and usage percentages. When Claude asks a multiple-choice question, it also sends the
question and its option names. For a tool, it also sends a keyed fingerprint, which
lets the monitor drop a request you have already answered on the PC. It never sends your prompts, code, commands or file
paths, though a question could mention them. It
isn't encrypted, so keep it on your home network. Every message is signed with a
shared token that is never sent, and the PC ignores an Allow that isn't signed by
the monitor.

The token lives in `~/claude-monitor/token` on the Pi and is made on first run.

## Licence

[MIT](LICENSE)
