"""Safety properties of the offline session gate."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('init_agent', Path(__file__).resolve().parents[1] / 'tools/init_agent.py')
init = importlib.util.module_from_spec(spec)
spec.loader.exec_module(init)


class InitTests(unittest.TestCase):
    def test_environment_never_reports_secret_values(self):
        with patch.dict('os.environ', {key: 'secret-sentinel' for key in init.KEYS}):
            self.assertNotIn('secret-sentinel', str(init.environment()))

    def test_failure_exit_and_repeatability(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(init, 'ROOT', root), patch.object(init, 'runtime', return_value=('runtime', 'fail', 'unsupported')), patch('builtins.print'):
                self.assertEqual(init.main(), 1)
                first = json.loads((root / 'init_report.json').read_text())
                self.assertEqual(init.main(), 1)
                second = json.loads((root / 'init_report.json').read_text())
            first.pop('timestamp')
            second.pop('timestamp')
            self.assertEqual(first, second)

    def test_invalid_state_fails_without_mutating(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'agent_state.json'
            path.write_text('{}')
            before = path.stat().st_mtime_ns
            with patch.object(init, 'ROOT', Path(directory)):
                self.assertEqual(init.state()[1], 'fail')
            self.assertEqual(path.read_text(), '{}')
            self.assertEqual(path.stat().st_mtime_ns, before)
