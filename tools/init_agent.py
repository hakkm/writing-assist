#!/usr/bin/env python3
"""Offline agent readiness checks. Report contract: init_report.schema.json."""
from __future__ import annotations

import ast
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
TEST_COMMAND = 'PYTHONPATH=src python3 -m unittest discover -s tests -v'
KEYS = ('WRITING_ASSIST_API_KEY', 'OPENAI_API_KEY', 'GEMINI_API_KEY',
        'OPENROUTER_API_KEY', 'GROQ_API_KEY')


def runtime():
    return ('runtime', 'pass' if sys.version_info >= (3, 10) else 'fail',
            f'Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}; requires >=3.10')


def dependencies():
    # The project currently lists simple >= requirements; reject unsupported syntax.
    source = (ROOT / 'pyproject.toml').read_text()
    section = source.split('[project]', 1)[1].split('\n[', 1)[0]
    match = re.search(r'^dependencies\s*=\s*(\[.*?\])', section, re.M | re.S)
    requirements = ast.literal_eval(match.group(1))
    failures = []
    for requirement in requirements:
        parsed = re.fullmatch(r'([A-Za-z0-9_-]+)>=(\d+(?:\.\d+)*)', requirement)
        if not parsed:
            failures.append('unsupported requirement syntax')
            continue
        name, minimum = parsed.groups()
        try:
            version = importlib.metadata.version(name)
            # PEP 440 ordering, including prereleases, via setuptools' bundled parser.
            from packaging.version import Version
            if Version(version) < Version(minimum):
                failures.append(f'{name} below minimum')
        except importlib.metadata.PackageNotFoundError:
            failures.append(f'{name} missing')
    return ('dependencies', 'fail' if failures else 'pass',
            '; '.join(failures) if failures else 'All project dependencies meet pyproject.toml minimums')


def test_command():
    ready = (shutil.which('python3') is not None and
             importlib.util.find_spec('unittest') is not None and
             (ROOT / 'src/writing_assist').is_dir() and
             any((ROOT / 'tests').glob('test_*.py')) and
             TEST_COMMAND in (ROOT / 'AGENTS.md').read_text())
    return ('test_command', 'pass' if ready else 'fail', TEST_COMMAND)


def environment():
    # Never include values, exception strings, or provider configuration in reports.
    present = [name for name in KEYS if os.environ.get(name, '').strip()]
    return ('required_env', 'pass',
            'No required env vars for offline agent work; optional keys present: ' +
            (', '.join(present) or 'none'))


def state():
    paths = ('agent_state.json', 'task_board.json')
    stale = []
    for name in paths:
        path = ROOT / name
        value = json.loads(path.read_text())
        if name == 'agent_state.json':
            if not isinstance(value, dict) or not all(k in value for k in
                    ('active_task_id', 'touched_files', 'assumptions', 'blockers', 'next_action')):
                return ('state_freshness', 'fail', 'agent_state.json has invalid structure')
            if not all(isinstance(value[k], list) for k in ('touched_files', 'assumptions', 'blockers')) or not all(
                    isinstance(value[k], str) for k in ('active_task_id', 'next_action')):
                return ('state_freshness', 'fail', 'agent_state.json has invalid field types')
        elif not isinstance(value, list):
            return ('state_freshness', 'fail', 'task_board.json must be a list')
        age = time.time() - path.stat().st_mtime
        if age > 7 * 86400 or age < -300:
            stale.append(name)
    return ('state_freshness', 'warn' if stale else 'pass',
            'Stale (>7 days) or future-dated (>5 minutes): ' + ', '.join(stale)
            if stale else 'Workbench state is valid and fresh (<=7 days)')


def desktop():
    sys.path.insert(0, str(ROOT / 'src'))
    from writing_assist.readiness import check_ui_dependencies
    return check_ui_dependencies()


def main():
    probes = []
    for probe in (runtime, dependencies, test_command, environment, state, desktop):
        started = time.monotonic()
        try:
            name, status, detail = probe()
        except Exception:
            # Sanitized: underlying exceptions can contain arbitrary file contents.
            name, status, detail = probe.__name__, 'fail', 'Probe could not complete; check documented inputs'
        if time.monotonic() - started > 3:
            status, detail = 'fail', 'Probe exceeded three-second budget'
        probes.append(dict(name=name, status=status, detail=detail))
    report = {'schema_version': 1, 'timestamp': datetime.now(timezone.utc).isoformat(),
              'repo_paths': ['src/writing_assist', 'tests', 'tools', 'docs'],
              'test_command': TEST_COMMAND, 'probes': probes}
    (ROOT / 'init_report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
    return int(any(p['status'] == 'fail' for p in probes))


if __name__ == '__main__':
    sys.exit(main())
