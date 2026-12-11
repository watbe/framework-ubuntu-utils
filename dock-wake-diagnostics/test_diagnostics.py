import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('diagnostics',
    Path(__file__).with_name('dock-wake-diagnostics.py'))
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)


class DiagnosticsTests(unittest.TestCase):
    def test_guard_requires_exact_dock_and_laptop_ac(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dock = root / 'bus/usb/devices/2-1.3'
            dock.mkdir(parents=True)
            for name, value in [('idVendor', '0bda'), ('idProduct', '8153'), ('serial', 'dock-one')]:
                (dock / name).write_text(value)
            ac = root / 'class/power_supply/ACAD'
            ac.mkdir(parents=True)
            (ac / 'type').write_text('Mains')
            (ac / 'online').write_text('1')
            identity = d.usb_identity(dock)
            self.assertTrue(d.dock_on_ac(identity, root))
            # No monitor is present in this fixture: loss of video must not release the guard.
            self.assertFalse(d.dock_on_ac('other-dock', root))
            (ac / 'online').write_text('0')
            peripheral = root / 'class/power_supply/trackpad'
            peripheral.mkdir()
            (peripheral / 'type').write_text('Battery')
            (peripheral / 'online').write_text('1')
            self.assertFalse(d.dock_on_ac(identity, root))
            (ac / 'online').write_text('1')
            (dock / 'serial').unlink()
            self.assertFalse(d.dock_on_ac(identity, root))

    def test_guard_releases_existing_lock_when_undocked(self):
        recorder = object.__new__(d.Recorder)
        recorder.dock_identity = 'configured'
        recorder.guard_fd = 123
        with patch.object(d, 'dock_on_ac', return_value=False), \
             patch.object(d.os, 'close') as close, \
             patch.object(recorder, 'record'):
            recorder.update_guard()
            close.assert_called_once_with(123)
            self.assertIsNone(recorder.guard_fd)

    def test_missing_and_disappearing_hardware(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            display = root / 'class/drm/card7-DP-2'
            display.mkdir(parents=True)
            (display / 'status').write_text('connected\n')
            (display / 'edid').write_bytes(b'example-monitor')
            internal = root / 'class/drm/card7-eDP-1'
            internal.mkdir()
            (internal / 'status').write_text('connected\n')
            state = d.snapshot(root, root)
            self.assertEqual(d.external_displays(state), {'card7-DP-2'})
            self.assertEqual(state['displays']['card7-DP-2']['edid_bytes'], 15)
            self.assertNotIn('example-monitor', str(state))
            (display / 'status').write_text('disconnected\n')
            (display / 'edid').unlink()
            state = d.snapshot(root, root)
            self.assertEqual(d.external_displays(state), set())
            self.assertIsNone(state['displays']['card7-DP-2']['edid_bytes'])

    def test_sleep_releases_inhibitor_even_when_snapshot_fails(self):
        recorder = object.__new__(d.Recorder)
        recorder.timers = []
        parameters = d.GLib.Variant('(b)', (True,))
        with patch.object(d, 'snapshot', side_effect=OSError('disappeared')), \
             patch.object(recorder, 'release') as release:
            with self.assertRaises(OSError):
                recorder.on_sleep(None, None, None, None, None, parameters)
            release.assert_called_once()

    def test_resume_compares_pre_sleep_display(self):
        recorder = object.__new__(d.Recorder)
        recorder.expected = {'card7-DP-2'}
        recorder.previous = None
        state = {'displays': {'card7-eDP-1': {'status': 'connected'}}}
        with patch.object(d, 'snapshot', return_value=state), \
             patch.object(recorder, 'record') as record:
            recorder.capture('resume-30s', compare=True)
            self.assertEqual(record.call_args.args[0], 'resume-comparison')
            self.assertEqual(record.call_args.args[1]['missing'], ['card7-DP-2'])


if __name__ == '__main__':
    unittest.main()
