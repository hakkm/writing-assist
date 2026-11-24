#!/usr/bin/env python3
"""Install/update an isolated desktop copy. Never changes the development checkout."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import uuid

DEFAULT_REPO = 'https://github.com/hakkm/writing-assist.git'


def run(args: list[str], **kwargs) -> None:
    subprocess.run(args, check=True, timeout=300, **kwargs)


def switch(link: Path, target: Path) -> None:
    temporary = link.with_name(link.name + '.new')
    temporary.unlink(missing_ok=True)
    temporary.symlink_to(target)
    temporary.replace(link)


def launcher(current: Path) -> str:
    return '#!/bin/sh\nset -eu\nexec ' + shlex.quote(str(current / 'venv/bin/python')) + ' -m writing_assist "$@"\n'


def install(root: Path, bin_dir: Path, apps: Path, repo: str, ref: str, python: str) -> None:
    root.mkdir(parents=True, exist_ok=True)
    current = root / 'current'
    old = current.resolve() if current.is_symlink() else None
    release = root / 'releases' / uuid.uuid4().hex
    release.mkdir(parents=True)
    try:
        run(['git', 'clone', '--depth', '1', '--single-branch', '--branch', ref, '--', repo, str(release / 'repo')])
        run([python, '-m', 'venv', '--system-site-packages', str(release / 'venv')])
        interpreter = str(release / 'venv/bin/python')
        run([interpreter, '-m', 'pip', 'install', str(release / 'repo')])
        run([interpreter, '-c', 'from writing_assist.readiness import check_ui_dependencies; '
             '_, status, detail = check_ui_dependencies(); print(detail); '
             'raise SystemExit(status == "fail")'], cwd=release)
        # Stage installation metadata before activation. No API keys are read or copied.
        (release / 'install.json').write_text(json.dumps({'repo': repo, 'ref': ref, 'python': python}, indent=2) + '\n')
        bin_dir.mkdir(parents=True, exist_ok=True)
        apps.mkdir(parents=True, exist_ok=True)
        for name, content in {
            'writing-assist': launcher(current),
            'writing-assist-update': '#!/bin/sh\nset -eu\nexec ' + shlex.quote(python) + ' ' + shlex.quote(str(current / 'repo/tools/laptop_install.py')) + ' "$@"\n',
        }.items():
            path = bin_dir / name
            path.write_text(content)
            path.chmod(0o755)
        executable = str(bin_dir / 'writing-assist').replace('\\', '\\\\').replace('"', '\\"').replace('`', '\\`').replace('$', '\\$').replace('%', '%%')
        (apps / 'io.github.writingassist.App.desktop').write_text(
            '[Desktop Entry]\nType=Application\nName=Writing Assist\n'
            f'Exec="{executable}"\nIcon=accessories-text-editor\nTerminal=false\nCategories=Utility;TextTools;\n')
        if old:
            switch(root / 'previous', old)
        switch(current, release)
    except BaseException:
        # An activated release must never be removed, even on interruption.
        if not current.is_symlink() or current.resolve() != release:
            shutil.rmtree(release)
        raise
    print('Installed. Close any running Writing Assist instance, then reopen it from your app menu.')
    print(f'Launcher: {bin_dir / "writing-assist"}')
    print('Update with writing-assist-update; undo with writing-assist-update --rollback.')


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', help='Git URL (HTTPS or an SSH URL accessible from this laptop)')
    parser.add_argument('--ref', help='Branch or tag; defaults to main')
    parser.add_argument('--rollback', action='store_true')
    args = parser.parse_args(argv)
    home = Path.home()
    root = Path(os.environ.get('XDG_DATA_HOME', home / '.local/share')) / 'writing-assist'
    # Serialize updates and rollbacks, including installs from another checkout.
    import fcntl
    root.mkdir(parents=True, exist_ok=True)
    with (root / '.install.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if args.rollback:
                previous, current = root / 'previous', root / 'current'
                if not previous.is_symlink() or not previous.resolve().is_dir() or not current.is_symlink():
                    raise ValueError('No previous installation is available')
                target, old = previous.resolve(), current.resolve()
                switch(current, target)
                switch(previous, old)
                print('Rolled back. Close and reopen Writing Assist.')
                return 0
            config = root / 'current/install.json'
            saved = json.loads(config.read_text()) if config.exists() else {}
            install(root, home / '.local/bin', root.parent / 'applications',
                    args.repo or saved.get('repo', DEFAULT_REPO),
                    args.ref or saved.get('ref', 'main'),
                    saved.get('python', sys.executable))
            return 0
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            print(f'Installation failed: {exc}', file=sys.stderr)
            return 1


if __name__ == '__main__':
    raise SystemExit(main())
