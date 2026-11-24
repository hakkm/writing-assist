import json
from pathlib import Path
import unittest
from tools.scope_check import check_scope, matches


class ScopeTests(unittest.TestCase):
    def setUp(self):
        self.contract = json.loads(Path('outputs/scope/closed/T-001.json').read_text())

    def test_glob_semantics(self):
        self.assertTrue(matches('src/a/b.py', 'src/**'))
        self.assertFalse(matches('src/a/b.py', 'src/*.py'))
        self.assertTrue(matches('src/a.py', 'src/**/*.py'))

    def test_allowed_forbidden_and_unknown(self):
        self.assertTrue(check_scope(self.contract, ['src/writing_assist/ui/window.py']).passed)
        for path in ['data/example.json', 'README.md', '../src/writing_assist/ui/a.py']:
            self.assertFalse(check_scope(self.contract, [path]).passed)
        self.contract['allowed_files'].append('data/**')
        self.assertFalse(check_scope(self.contract, ['data/example.json']).passed)

    def test_invalid_contracts(self):
        for field, value in [('forbidden_files', []), ('allowed_files', ['src/a.py']),
                             ('rollback_plan', 'see runbook'), ('approvals_required', 'case by case')]:
            with self.subTest(field=field):
                contract = {**self.contract, field: value}
                self.assertFalse(check_scope(contract, []).passed)
