#!/usr/bin/python3
"""Record suspend/resume display state, optionally preventing sleep on docked AC."""

import argparse
import hashlib
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import signal
import time

from gi.repository import Gio, GLib


def read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return None


def usb_identity(path):
    serial = read(path / 'serial')
    if not serial:
        return None
    identity = ':'.join((read(path / 'idVendor') or '',
                         read(path / 'idProduct') or '', serial))
    return hashlib.sha256(identity.encode()).hexdigest()


def dock_on_ac(identity, root=Path('/sys')):
    # A peripheral battery's online bit is not evidence of laptop AC power.
    ac = any(read(p / 'type') != 'Battery' and read(p / 'scope') != 'Device'
             and read(p / 'online') == '1'
             for p in (root / 'class/power_supply').glob('*'))
    dock = any(usb_identity(p) == identity
               for p in (root / 'bus/usb/devices').glob('*')
               if (p / 'idVendor').exists())
    return ac and dock


def snapshot(root=Path('/sys'), proc=Path('/proc')):
    result = {'displays': {}, 'typec': {}, 'usb': {}, 'power': {}}
    for p in sorted((root / 'class/drm').glob('card*-*')):
        if not (p / 'status').exists():
            continue
        values = {n: read(p / n) for n in ('status', 'enabled', 'dpms')}
        try:
            edid = (p / 'edid').read_bytes()
            values['edid_bytes'] = len(edid)
            values['edid_sha256'] = hashlib.sha256(edid).hexdigest() if edid else None
        except OSError:
            values['edid_bytes'] = None
        result['displays'][p.name] = values
    for p in sorted((root / 'class/typec').glob('port*')):
        result['typec'][p.name] = {
            n: read(p / n) for n in (
                'data_role', 'power_role', 'power_operation_mode', 'orientation',
                'supports_usb_power_delivery', 'number_of_alternate_modes')
            if (p / n).exists()
        }
    for p in sorted((root / 'bus/usb/devices').glob('*')):
        if not (p / 'idVendor').exists():
            continue
        result['usb'][p.name] = {
            n: read(p / n) for n in ('idVendor', 'idProduct', 'product',
                'power/wakeup', 'power/control', 'power/runtime_status')
        }
    for p in sorted((root / 'class/power_supply').glob('*')):
        result['power'][p.name] = {
            n: read(p / n) for n in ('online', 'status') if (p / n).exists()
        }
    result['lid'] = [read(p) for p in sorted((proc / 'acpi/button/lid').glob('*/state'))]
    return result


def external_displays(state):
    return {name for name, info in state['displays'].items()
            if '-eDP-' not in name and '-LVDS-' not in name
            and info['status'] == 'connected'}


class Recorder:
    def __init__(self, directory, dock_identity=None):
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.logger = logging.getLogger('dock-wake')
        self.logger.setLevel(logging.INFO)
        handler = RotatingFileHandler(directory / 'events.jsonl', maxBytes=2_000_000,
                                      backupCount=4)
        self.logger.addHandler(handler)
        self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        self.fd = None
        self.guard_fd = None
        self.dock_identity = dock_identity
        self.previous = None
        self.expected = set()
        self.timers = []
        self.sleeping = False
        self.bus.signal_subscribe('org.freedesktop.login1',
            'org.freedesktop.login1.Manager', 'PrepareForSleep', None, None,
            Gio.DBusSignalFlags.NONE, self.on_sleep)
        self.inhibit()
        self.record('started', {'kernel': os.uname().release,
                               'bios': read(Path('/sys/class/dmi/id/bios_version'))})
        self.capture('initial')
        self.update_guard()

    def update_guard(self):
        wanted = bool(self.dock_identity and dock_on_ac(self.dock_identity))
        if wanted and self.guard_fd is None:
            try:
                reply, fds = self.bus.call_with_unix_fd_list_sync(
                    'org.freedesktop.login1', '/org/freedesktop/login1',
                    'org.freedesktop.login1.Manager', 'Inhibit',
                    GLib.Variant('(ssss)', ('sleep:handle-lid-switch',
                        'Docked AC keep-awake',
                        'Keep laptop awake while the configured dock and AC are connected',
                        'block')), None, Gio.DBusCallFlags.NONE, 1000, None, None)
                self.guard_fd = fds.get(reply.unpack()[0])
                self.record('keep-awake-enabled', None)
            except GLib.Error as error:
                self.record('keep-awake-error', str(error))
        elif not wanted and self.guard_fd is not None:
            self.release_guard()
            self.record('keep-awake-disabled', None)

    def release_guard(self):
        if self.guard_fd is not None:
            os.close(self.guard_fd)
            self.guard_fd = None

    def record(self, event, data):
        self.logger.info(json.dumps({'time': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
            'boottime': time.clock_gettime(time.CLOCK_BOOTTIME),
            'monotonic': time.monotonic(), 'event': event, 'data': data}, sort_keys=True))

    def inhibit(self):
        # A delay lock permits a short pre-sleep snapshot; it does not prevent sleep.
        try:
            reply, fds = self.bus.call_with_unix_fd_list_sync(
                'org.freedesktop.login1', '/org/freedesktop/login1',
                'org.freedesktop.login1.Manager', 'Inhibit',
                GLib.Variant('(ssss)', ('sleep', 'Dock wake diagnostics',
                    'Record display state before sleep', 'delay')),
                None, Gio.DBusCallFlags.NONE, 1000, None, None)
            self.fd = fds.get(reply.unpack()[0])
        except GLib.Error as error:
            self.record('inhibitor-unavailable', str(error))

    def release(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def capture(self, event, compare=False):
        state = snapshot()
        if compare or state != self.previous:
            self.record(event, state)
        self.previous = state
        if compare:
            missing = self.expected - external_displays(state)
            self.record('resume-comparison', {'checkpoint': event,
                'expected': sorted(self.expected), 'missing': sorted(missing),
                'note': 'Missing can also mean intentionally unplugged during sleep.'})
        return GLib.SOURCE_REMOVE

    def on_sleep(self, connection, sender, path, interface, member, parameters):
        self.sleeping = parameters.unpack()[0]
        if self.sleeping:
            for timer in self.timers:
                if GLib.MainContext.default().find_source_by_id(timer):
                    GLib.source_remove(timer)
            self.timers.clear()
            try:
                state = snapshot()
                self.expected = external_displays(state)
                self.record('before-sleep', state)
                self.previous = state
            finally:
                self.release()
        else:
            self.inhibit()
            self.capture('resume-0s', compare=True)
            for seconds in (2, 10, 30):
                self.timers.append(GLib.timeout_add_seconds(
                    seconds, self.capture, f'resume-{seconds}s', True))

    def poll(self):
        if not self.sleeping:
            self.update_guard()
            self.capture('state-change')
        return GLib.SOURCE_CONTINUE


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', action='store_true', help='Print state once; do not monitor')
    parser.add_argument('--keep-awake-config', type=Path,
                        help='Opt-in JSON file identifying the dock to keep awake on AC')
    parser.add_argument('--configure-keep-awake', type=Path,
                        help='Write config for the single connected RTL8153 dock NIC')
    parser.add_argument('--state-dir', type=Path, default=Path(
        os.environ.get('XDG_STATE_HOME', str(Path.home() / '.local/state')))
        / 'framework-dock-wake')
    args = parser.parse_args()
    if args.configure_keep_awake:
        candidates = [p for p in Path('/sys/bus/usb/devices').glob('*')
                      if read(p / 'idVendor') == '0bda'
                      and read(p / 'idProduct') == '8153' and usb_identity(p)]
        if len(candidates) != 1:
            parser.error('Expected exactly one connected RTL8153 dock NIC with a serial number')
        os.umask(0o077)
        args.configure_keep_awake.parent.mkdir(parents=True, exist_ok=True)
        args.configure_keep_awake.write_text(json.dumps(
            {'dock_identity_sha256': usb_identity(candidates[0])}) + '\n')
        print('Configured keep-awake for the connected dock NIC; serial is stored as a hash.')
        return
    if args.snapshot:
        print(json.dumps(snapshot(), indent=2, sort_keys=True))
        return
    os.umask(0o077)
    identity = None
    if args.keep_awake_config:
        identity = json.loads(args.keep_awake_config.read_text())['dock_identity_sha256']
        if not isinstance(identity, str) or len(identity) != 64:
            parser.error('Invalid dock identity')
    recorder = Recorder(args.state_dir, identity)
    loop = GLib.MainLoop()
    def stop():
        loop.quit()
        return GLib.SOURCE_REMOVE
    for sig in (signal.SIGTERM, signal.SIGINT):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, stop)
    GLib.timeout_add_seconds(2, recorder.poll)
    try:
        loop.run()
    finally:
        recorder.release()
        recorder.release_guard()
        recorder.record('stopped', None)


if __name__ == '__main__':
    main()
