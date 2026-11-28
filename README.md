# vibegamepadctl

[![tests](https://img.shields.io/github/actions/workflow/status/sunnystew/vibegamepadctl/tests.yml?branch=main&label=tests&style=for-the-badge)](https://github.com/sunnystew/vibegamepadctl/actions/workflows/tests.yml)
[![nightly](https://img.shields.io/github/actions/workflow/status/sunnystew/vibegamepadctl/tests.yml?branch=nightly&label=nightly&style=for-the-badge)](https://github.com/sunnystew/vibegamepadctl/actions/workflows/tests.yml?query=branch%3Anightly)

Read **raw data** from a Linux gamepad straight out of `/dev/input/event*` — no
libraries, no gamepad database, no assumptions about how many buttons or axes a
device has. Entirely vibe coded, hence the name.

* **Selectable device.** Pick a gamepad by index, `/dev` path, by-id name, USB id
  (`0079:0006`) or name substring, and see the USB device (`lsusb`) it belongs to.
* **No fixed button count.** Capabilities are queried from the device itself
  (`EVIOCGBIT`), so a 12-button pad, a 20-button pad and an unknown future pad all
  work. Codes the tool has no name for still print (`KEY_0x2d1`).
* **Raw values.** Kernel timestamp, event type, code, code name and value. Axis
  ranges (`min`/`max`/`fuzz`/`flat`) come from `EVIOCGABS`, not a table.
* **Machine readable.** Text, JSON Lines, CSV, or a full state view per frame.

Python 3.8+, standard library only.

## Install / run

Nothing to install, straight from the checkout:

```sh
python3 -m vibegamepadctl list
./bin/vibegamepadctl list        # wrapper around the line above
```

For a real command on your `PATH` — no root, no system packages touched:

```sh
./install.sh
vibegamepadctl --version
```

`install.sh` creates a virtual environment at
`~/.local/share/vibegamepadctl/venv`, installs the package into it and symlinks
`vibegamepadctl` into `~/.local/bin` (`mkdir`ed if missing). Re-run it any time to
upgrade from the current sources; `./install.sh --uninstall` removes the venv and
the link. Override the locations with `XDG_DATA_HOME` and
`VIBEGAMEPADCTL_BIN_DIR`.

On Arch and many other setups a fresh terminal does **not** put `~/.local/bin` on
`PATH`. If `vibegamepadctl` is not found in a new terminal, let the installer add
a guarded line to `~/.bashrc`:

```sh
./install.sh --add-to-path
```

It appends, once:

```sh
# vibegamepadctl: local bin on PATH
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) export PATH="$HOME/.local/bin:$PATH" ;; esac
```

Or add the equivalent `export PATH="$HOME/.local/bin:$PATH"` to your own shell
profile. Note that the line lands after `.bashrc`'s "not interactive" guard, so it
applies to interactive terminals (and anything they start), not to bare
non-interactive `bash -c` scripts.

<details>
<summary>Doing the same by hand</summary>

```sh
python3 -m venv ~/.local/share/vibegamepadctl/venv
~/.local/share/vibegamepadctl/venv/bin/pip install .
mkdir -p ~/.local/bin
ln -sf ~/.local/share/vibegamepadctl/venv/bin/vibegamepadctl ~/.local/bin/vibegamepadctl
```

`pip install --user .` is refused by PEP 668 on Arch/Fedora/Debian
(`error: externally-managed-environment`), which is why the venv is used. `pipx
install .` is an equally fine alternative. `bin/vibegamepadctl` is a checkout
helper only — copying it into `/usr/local/bin` will not work, because the package
has to be importable.

</details>

## Find a device

```sh
$ vibegamepadctl list
  #  DEVICE               BUTTONS  AXES  USB ID     NAME
  0  /dev/input/event4         12     6  0079:0006  Microntek              USB Joystick
                                                    lsusb: DragonRise Inc. PC TWIN SHOCK Gamepad
```

`list` hides non-gamepad input devices (`--all` shows everything). `--usb` shows
the USB side and which input nodes each device exposed:

```sh
$ vibegamepadctl list --usb
...
Bus 004 Device 005  ID 0079:0006  DragonRise Inc. PC TWIN SHOCK Gamepad
    -> /dev/input/event4    Microntek              USB Joystick  (12 buttons, 6 axes)
```

Both listings accept `--json`. Devices are matched to `lsusb` through sysfs
(`busnum`/`devnum`), so a USB device exposing several input nodes is still
attributed correctly.

## Inspect what the device reports

```sh
$ vibegamepadctl info -d 0
Device      /dev/input/event4
Name        Microntek              USB Joystick
lsusb       DragonRise Inc. PC TWIN SHOCK Gamepad (0079:0006, bus 004 device 005)
USB id      0079:0006
Bus         USB (0x0003)  version 0x0110
Phys        usb-0000:00:1d.0-1.5/input0
Event types EV_KEY EV_ABS EV_MSC EV_FF

Buttons     12 (discovered from the device, no fixed list)
  BTN_TRIGGER (BTN_JOYSTICK)  0x120  value 0..1
  BTN_THUMB                   0x121  value 0..1
  ...
Axes        6
  ABS_X      0x000  min=0 max=255 fuzz=0 flat=15 res=0
  ABS_HAT0X  0x010  min=-1 max=1 fuzz=0 flat=0 res=0
  ...
```

The button and axis lists come from the device's own capability bitmaps, so they
are complete for any pad, including ones with more buttons than the classic
layouts. `--json` gives the same data with every code and range.

## Stream raw events

```sh
vibegamepadctl monitor -d 0                      # raw values
vibegamepadctl monitor -d 0079:0006 --normalize  # axes also as -1..1 / 0..1
vibegamepadctl monitor -d 0 --format state       # full button + axis state per frame
vibegamepadctl monitor -d 0 --format json        # JSON Lines for scripts
vibegamepadctl monitor -d 0 --format csv --duration 5 > pad.csv
vibegamepadctl monitor -d 0 --type EV_ABS --code ABS_X,ABS_Y
```

Text:

```
   12.345678  EV_KEY  BTN_SOUTH (BTN_A, BTN_GAMEPAD)  = 1
   12.345678  EV_ABS  ABS_X                          = -32768
   12.345678  EV_SYN  SYN_REPORT                     = 0
```

JSON Lines:

```json
{"t":12.345678,"type":"EV_ABS","code":0,"name":"ABS_X","value":-32768,"normalized":-1.0,"min":-32768,"max":32767}
```

`state` prints one block per frame (`SYN_REPORT`) with every held button and the
current value of every axis — the quickest way to find out which code a physical
button produces:

```
   12.345678  buttons: BTN_SOUTH BTN_TL
              axes:    ABS_X=-32768 ABS_Y=0 ABS_HAT0X=0 ABS_HAT0Y=0
```

`state` keeps working when the kernel's event queue overflows: on `SYN_DROPPED`
the rest of that frame is thrown away and the held buttons and axis values are
re-read from the device, so the next frame is not built on stale state. `json`
and `csv` captures also keep a `SYN_DROPPED` record of their own (`EV_SYN`, code
3, kept even under `--no-syn`), so a redirected capture still records that the
kernel dropped events even though the warning only goes to stderr. `--no-syn`
hides `EV_SYN` lines but never the frames — `state` uses `SYN_REPORT`
as its frame delimiter and prints no line for it. Unplugging the pad ends
`monitor` with `gamepad disconnected: ...` instead of a traceback.

Options: `--count N`, `--duration SECONDS`, `--wait` (block until a gamepad
appears instead of exiting when none is connected), `--grab` (exclusive; other
apps stop receiving input), `--no-syn`, `--no-timestamp`, `--no-header`,
`--normalize`, `--type`, `--code`.

## Check a capture

`scripts/summarise_capture.py` reads a `--format json` capture and reports which
buttons fired, each axis's observed range against the range the device advertises,
and any advertised code that never appeared — useful for confirming that a pad's
documented buttons and axes really all work.

```sh
./bin/vibegamepadctl monitor -d 0 --format json --duration 60 > pad-capture.jsonl
python3 scripts/summarise_capture.py pad-capture.jsonl
```

```
Buttons   12 advertised, 12 fired, 0 missing, 0 unexpected
  BUTTON                      PRESSES  RELEASES  RESULT
  BTN_TRIGGER (BTN_JOYSTICK)        3         3  pressed 3 times
  ...
Axes      6 advertised, 6 moved, 0 missing
  AXIS          MIN     MAX  DEVICE RANGE    EVENTS  RESULT
  ABS_X           0     255  [0, 255]           801  full range
  ABS_HAT0X      -1       1  [-1, 1]             16  full range
  ...
NOTE      every advertised button and axis appeared; nothing unexpected
```

An axis is `full range` when the capture reached the advertised `min`/`max`,
`partial` when it only used part of it, `static` when it reported but never
changed, and `unseen` when it produced no event at all. Buttons are checked for
matching releases, double presses and presses still held at the end.

Options: `-d` picks the pad used for the "advertised" side (same forms as the
tool; default is the only gamepad), `--no-device` summarises a capture with no pad
attached, `--json` prints the summary as JSON, and `--strict` exits 1 when
advertised codes are missing or a button never released. `-` reads stdin.

## Device selection

`-d/--device` (or `$VIBEGAMEPADCTL_DEVICE`) accepts, in this order:

| Form | Example |
| --- | --- |
| index from `list` | `0`, `#1` |
| device path | `/dev/input/event4` |
| by-id symlink name | `usb-Microntek_USB_Joystick-event-joystick` |
| USB vendor:product | `0079:0006`, `usb:0079:0006` |
| name substring | `microntek`, `joystick` |
| `phys` substring | `usb-0000:00:1d.0-1.5` |

Without `-d`, the single connected gamepad is used; if several are found the tool
lists the candidates instead of guessing. Non-gamepad nodes (keyboards, mice) are
reachable through a path or an index from `list --all`.

## Permissions

Input nodes are normally `root:input 0660`, so reading them needs permission.
Choose one:

**Add your user to the `input` group** (log out and back in afterwards):

```sh
sudo usermod -aG input "$USER"
```

**Or** grant the active session access with a udev rule,
`/etc/udev/rules.d/60-vibegamepadctl.rules`. udev does not support `|` alternation
in `KERNEL` patterns, so each node pattern needs its own rule:

```
# /etc/udev/rules.d/60-vibegamepadctl.rules
SUBSYSTEM=="input", KERNEL=="js*", TAG+="uaccess"
SUBSYSTEM=="input", KERNEL=="event*", TAG+="uaccess"
```

```sh
sudo udevadm control --reload-rules
sudo udevadm trigger
```

`TAG+="uaccess"` relies on systemd-logind ACLs (the default on Arch and Fedora;
on other systems use `GROUP="input", MODE="0660"` on those same two rules
instead, and add yourself to the group).

`list` works with no permissions at all: it reads sysfs. `info` degrades to sysfs
data when a node cannot be opened, and `monitor` prints the same instructions as
the command above.

## How it works

* sysfs (`/sys/class/input/eventN/device/**`) enumerates devices, names, ids and
  capability bitmaps — this is what makes the tool device-agnostic.
* `EVIOCGBIT` / `EVIOCGABS` / `EVIOCGID` ioctls fetch live capabilities, axis
  ranges and device ids when the node is opened.
* `struct input_event` (native `timeval` + `u16` + `u16` + `s32`) is decoded from
  the node, so no `libevdev` or `python-evdev` is needed.

## Development

```sh
python3 -m unittest discover -s tests -v
```

Tests cover the binary event decoder, sysfs/evdev bitmap decoding, code-name
fallbacks and axis normalisation, plus sysfs device enumeration, lsusb
correlation and every device-selection form (index, path, by-id, USB id, name,
phys) — all with synthetic trees and captures, so no gamepad is required.

CI (`.github/workflows/tests.yml`) runs those tests plus a CLI smoke test on
Python 3.8–3.13 for every push to `main` and to the `nightly` branch, where
in-progress work lands before it is merged; the two badges at the top are the
latest status of each.

## Troubleshooting

| Symptom | Cause / fix |
| --- | --- |
| `error: externally-managed-environment` | PEP 668 system Python; use `./install.sh` (venv) or `pipx`, never `--break-system-packages` |
| `Permission denied opening /dev/input/eventN` | see [Permissions](#permissions) |
| `No gamepad found.` | check `list --all`; a pad that only offers `hidraw` is not usable through evdev |
| `Several gamepads are connected` | pass `-d` with an index, path or USB id |
| `gamepad disconnected: No such device` | the pad was unplugged (or its node went away); reconnect and run it again, or start with `--wait` |
| Axis values appear only with `--normalize` | raw values are device units; ranges come from the device, not from a fixed scale |
| No output from `monitor` | nothing is being pressed; move sticks or press a button |
