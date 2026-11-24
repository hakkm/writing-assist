import contextlib
import io
import subprocess
import unittest
from unittest.mock import patch

from writing_assist.readiness import check_ui_dependencies
from writing_assist.cli import main


class ReadinessTests(unittest.TestCase):
    def test_native_dependency_results(self):
        for code, expected in [(0, 'pass'), (10, 'fail'), (11, 'fail'), (12, 'fail'), (-11, 'fail')]:
            with self.subTest(code=code), patch('writing_assist.readiness.subprocess.run') as run:
                run.return_value.returncode = code
                result = check_ui_dependencies()
                self.assertEqual(result[1], expected)
                self.assertEqual(run.call_args.kwargs['timeout'], 2)
                if code:
                    self.assertIn('sudo apt install', result[2])

    def test_timeout_fails(self):
        with patch('writing_assist.readiness.subprocess.run', side_effect=subprocess.TimeoutExpired('python', 2)):
            self.assertEqual(check_ui_dependencies()[1], 'fail')

    def test_cli_reports_failure_and_exits_nonzero(self):
        stderr = io.StringIO()
        with patch('writing_assist.readiness.check_ui_dependencies', return_value=('desktop', 'fail', 'GTK 4 missing; install packages')), contextlib.redirect_stderr(stderr):
            self.assertEqual(main([]), 1)
        self.assertIn('GTK 4 missing', stderr.getvalue())

    def test_cli_version_does_not_require_desktop(self):
        with patch('writing_assist.readiness.check_ui_dependencies') as check, contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as result:
                main(['--version'])
            self.assertEqual(result.exception.code, 0)
            check.assert_not_called()

    def test_headless_launch_check_fails_with_guidance(self):
        with patch('writing_assist.readiness.subprocess.run') as run:
            run.return_value.returncode = 13
            result = check_ui_dependencies(require_display=True)
            self.assertEqual(result[1], 'fail')
            self.assertIn('headless VPS', result[2])
            self.assertIn('Gtk.init_check()', run.call_args.args[0][2])

    def test_agent_dependency_check_does_not_need_display(self):
        with patch('writing_assist.readiness.subprocess.run') as run:
            run.return_value.returncode = 0
            self.assertEqual(check_ui_dependencies()[1], 'pass')
            self.assertNotIn('Gtk.init_check()', run.call_args.args[0][2])
