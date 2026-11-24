"""Check repository-relative paths. Globs: * stays in a segment; ** crosses directories."""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import fnmatch
import json
from pathlib import Path, PurePosixPath


def matches(path: str, pattern: str) -> bool:
    parts, glob = path.split('/'), pattern.split('/')

    def walk(i: int, j: int) -> bool:
        if j == len(glob):
            return i == len(parts)
        if glob[j] == '**':
            return walk(i, j + 1) or (i < len(parts) and walk(i + 1, j))
        return i < len(parts) and fnmatch.fnmatchcase(parts[i], glob[j]) and walk(i + 1, j + 1)
    return walk(0, 0)


@dataclass
class ScopeReport:
    task_id: str
    touched_files: list[str]
    violations: list[str]

    @property
    def passed(self) -> bool:
        return not self.violations


def check_scope(contract: dict, files: list[str]) -> ScopeReport:
    errors = []
    for field in ('task_id', 'goal', 'allowed_files', 'forbidden_files',
                  'acceptance_criteria', 'rollback_plan', 'approvals_required'):
        if not contract.get(field):
            errors.append(f'Missing or empty {field}')
    for field in ('allowed_files', 'forbidden_files'):
        patterns = contract.get(field, [])
        if not isinstance(patterns, list) or any(not isinstance(p, str) for p in patterns):
            errors.append(f'{field} must be a list of glob strings')
            continue
        for p in patterns:
            if p.startswith('/') or '..' in p.split('/') or '\\' in p:
                errors.append(f'Unsafe glob: {p}')
            if p.startswith(('src/', 'tools/', 'tests/')) and not any(c in p for c in '*?['):
                errors.append(f'Code paths must use globs: {p}')
    if 'see runbook' in str(contract.get('rollback_plan', '')).lower():
        errors.append('Rollback must contain explicit steps')
    if 'case by case' in str(contract.get('approvals_required', '')).lower():
        errors.append('Approvals must be enumerable')
    if errors:
        return ScopeReport(str(contract.get('task_id', '')), files, errors)
    for path in files:
        if not path or PurePosixPath(path).is_absolute() or '..' in path.split('/') or '\\' in path or str(PurePosixPath(path)) != path:
            errors.append(f'Unsafe path: {path}')
        elif any(matches(path, p) for p in contract['forbidden_files']):
            errors.append(f'Forbidden: {path}')
        elif not any(matches(path, p) for p in contract['allowed_files']):
            errors.append(f'Outside scope: {path}')
    return ScopeReport(contract['task_id'], files, errors)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('contract')
    parser.add_argument('files', nargs='*')
    parser.add_argument('--files-from', help='NUL-separated list, including both sides of renames')
    args = parser.parse_args()
    try:
        files = args.files
        if args.files_from:
            files += [p for p in Path(args.files_from).read_text().split('\0') if p]
        report = check_scope(json.loads(Path(args.contract).read_text()), files)
        print(json.dumps({**asdict(report), 'passed': report.passed}, indent=2))
        return int(not report.passed)
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        print(json.dumps({'passed': False, 'violations': [str(exc)]}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
