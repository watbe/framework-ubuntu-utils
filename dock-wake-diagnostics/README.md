# Dock wake diagnostics

Records evidence for intermittent external-display loss after suspend on the
Framework Laptop 13 Pro, with an optional docked-AC keep-awake workaround.
This prevents laptop suspend, but the 23 September capture confirmed display
loss also happens while the laptop stays awake. It is not a complete workaround.

## Install or remove

Run as your normal desktop user, without sudo:

```sh
bash dock-wake-diagnostics/install.sh
# Enable the docked-AC keep-awake workaround instead:
bash dock-wake-diagnostics/install.sh --keep-awake
# To remove the service (logs are retained):
bash dock-wake-diagnostics/install.sh --uninstall
```

Requires systemd user services, Python 3 and PyGObject (`python3-gi` on Ubuntu).
The installed copy runs independently of this checkout, starts with your user
session, and restarts on failure. It does not enable user lingering.

Logs are in `${XDG_STATE_HOME:-$HOME/.local/state}/framework-dock-wake/events.jsonl`.
There are at most five log files of approximately 2 MB each. Files created by the
service are private to your user. Monitor EDID is hashed; raw EDID, keystrokes,
window titles and screen contents are not recorded. Device names and USB IDs are
recorded. Check status with:

```sh
systemctl --user status framework-dock-wake.service
/usr/bin/python3 dock-wake-diagnostics/dock-wake-diagnostics.py --snapshot
```

## Docked-AC keep-awake workaround

`--keep-awake` identifies the connected dock using its RTL8153 Ethernet device's
USB vendor ID, product ID and serial number (stored as a hash). Installation
requires exactly one matching NIC. This targets the attached CM886 rather than
any arbitrary USB hub, and works even when Ethernet is not connected to a network.
An Ethernet-device disconnect/reset can briefly release the guard; this is not
a hardware-level guarantee against suspend.

While this dock and laptop AC power are both present, the service holds a logind
`sleep:handle-lid-switch` **block** inhibitor. It does not depend on monitor
detection. Screen blanking and locking continue normally. The guard releases
within approximately two seconds when the dock or AC is removed. Normal power
policy then applies; it does not itself issue a suspend command. User logout or
stopping the service also releases the guard. Explicit privileged requests can
override inhibitors; manual suspend may be blocked or require an override.

To pause it for manual suspend:

```sh
systemctl --user stop framework-dock-wake.service
# Restore it afterwards:
systemctl --user start framework-dock-wake.service
```

Reinstall without `--keep-awake` to return to diagnostics-only mode. This does
not alter GNOME settings, global logind configuration, BIOS or device drivers.

## Diagnostic recording

The recorder takes a logind **delay** inhibitor to write a snapshot before sleep,
then releases it immediately. It does not block sleep or change power policy.
If that permission is unavailable, it records the error and continues with
best-effort signal handling. It records immediately after resume and again at
2, 10 and 30 seconds, plus changes sampled every two seconds while awake. This
polling may miss shorter transitions. It never resets devices or changes display
configuration. A missing display after resume may also mean it was intentionally
unplugged while asleep; the recorder does not treat this as proof of a failure.

## Findings on this machine, 20–22 September 2026

- Ubuntu 26.04.1, kernel 7.0.0-31, Intel Panther Lake / `xe`, BIOS 03.02.
- UGREEN CM886 hub, Acer X38 S on DisplayPort, 3840×1600 at 60 Hz.
- On 20 September the system resumed at 15:05:45, before the lid opened at
  15:06:00. USB keyboard worked, but all external DRM connectors were disconnected
  and the external monitor's EDID was empty. GNOME saw only the internal panel.
- A DRM `detect` request, monitor power cycle and DisplayPort cable reconnection
  did not recover that failure. Reconnecting the hub to the laptop had recovered
  the earlier failure that morning.
- On 22 September the laptop resumed successfully at 21:34:09 after suspending
  at 00:04:36; keyboard wake and external video both worked without opening the lid.
- That **successful** resume also logged UCSI `unknown error 256`, failure to
  register partner alternate modes, and `GET_CABLE_PROPERTY failed (-5)`.
  Therefore those messages alone do not distinguish success from failure.
- The working USB-C partner also reported zero alternate modes, so this property
  alone is not a trustworthy failure detector on this platform.
- Automatic suspend on AC is already disabled in GNOME and external-monitor
  lid-close suspension is disabled. The caller responsible for the observed
  suspend requests is not established by the historical logs.

Current hypothesis: intermittent loss of the USB-C display path, including
while the monitor is blank and the laptop remains awake. The existing evidence cannot assign fault to the hub, laptop
firmware, or graphics driver, nor prove a timing race. Avoid automatic USB-C
controller resets: they can disturb charging and other attached devices, and
have not been demonstrated to recover this issue.

Next useful comparison: collect both a successful and failed resume with this
recorder, then compare with kernel logs (`journalctl -b -k --since ... --until ...`).
Testing direct laptop-to-monitor video with the keyboard still on the hub would
also isolate the hub's involvement, if a suitable adapter is available.

## Validation

```sh
python3 -m unittest discover -s dock-wake-diagnostics -p 'test_*.py'
bash -n dock-wake-diagnostics/install.sh
```

## Overnight failure on 23 September: no laptop suspend

The keep-awake inhibitor remained held from 21:43 on 22 September until the user
unplugged the dock at 07:49 on 23 September. Neither the system journal nor the
recorder showed a suspend during that interval.

- 00:29:50: external display off, still connected, with its 384-byte EDID.
- 03:50:59: EDID disappeared; this non-atomic snapshot still showed connected/on.
- 03:51:00: external connector reported disconnected.
- 03:51:04: internal panel activated despite the closed lid.
- No recorded USB or USB-C state changes at display loss; AC remained on.
- 07:49:38: user unplugged the dock.
- 07:49:44: after reconnection, the external display was connected/on with its
  original EDID again.

No relevant kernel or GNOME Shell error was logged at 03:51. Full laptop suspend
is therefore not required to trigger the fault. The monitor had been blank for
about 3 hours 21 minutes before detection disappeared; this does not establish a
particular monitor sleep timer as the cause. Disabling the monitor's Deep Sleep
setting is a candidate controlled test, not a verified fix. The existing
keep-awake guard remains active according to the user's preference.
