"""Exercise the switch decisions without contacting GitHub or restarting real services."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, call, Mock

from deploy import update


@unittest.skipUnless(os.name == "posix", "The deployment target uses POSIX directory symlinks")
class SwitchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        folder = patch.multiple(update, RELEASES=root, CURRENT=root / "current",
                                PREVIOUS=root / "previous", SWITCHING=root / "switching")
        folder.start()
        self.addCleanup(folder.stop)
        self.old = update.release("a" * 40)
        self.new = update.release("b" * 40)
        self.old.mkdir()
        self.new.mkdir()
        update.point(update.CURRENT, self.old)

    @patch.object(update, "restart")
    @patch.object(update, "request", return_value=(200, None, b'data-active="1"'))
    def test_unchanged_and_busy(self, request, restart):
        update.activate(self.old)
        request.assert_not_called()
        update.activate(self.new)
        restart.assert_not_called()
        self.assertFalse(update.SWITCHING.exists())
        self.assertEqual(update.target(update.CURRENT), self.old)

    @patch.object(update, "request", return_value=(200, None, b""))
    def test_failed_check_restores_previous(self, request):
        def simulate(dest):
            update.point(update.CURRENT, dest)
            if dest == self.new:
                raise RuntimeError("failed health check")

        with patch.object(update, "restart", side_effect=simulate) as restart:
            with self.assertRaisesRegex(RuntimeError, "health check"):
                update.activate(self.new)
            self.assertEqual(restart.call_args_list, [call(self.new), call(self.old)])
        self.assertEqual(update.target(update.CURRENT), self.old)
        self.assertFalse(update.SWITCHING.exists())

    @patch.object(update.subprocess, "run")
    def test_success_keeps_rollback(self, run):
        def response(port, path):
            active = update.target(update.CURRENT)
            status = 403 if port == 80 and path == "/tasks" else 200
            return status, active.name, b""

        with patch.object(update, "request", side_effect=response):
            update.activate(self.new)
        self.assertEqual(update.target(update.PREVIOUS), self.old)
        self.assertEqual(update.target(update.CURRENT), self.new)
        self.assertFalse(update.SWITCHING.exists())
        run.assert_called_once()

    def test_reject_invalid_version(self):
        with self.assertRaises(ValueError):
            update.release("../private")

    @patch.object(update.time, "sleep")
    @patch.object(update.subprocess, "check_output", return_value="b" * 40)
    @patch.object(update.subprocess, "run")
    def test_retry_and_fail_closed(self, run, output, sleep):
        run.side_effect = [Mock(returncode=128), Mock(returncode=0)]
        self.assertEqual(update.fetch(), self.new)
        self.assertEqual(run.call_count, 2)
        run.side_effect = [Mock(returncode=128)] * 3
        with self.assertRaises(SystemExit):
            update.fetch()
        output.assert_called_once()
        self.assertEqual(update.target(update.CURRENT), self.old)


if __name__ == "__main__":
    unittest.main()
