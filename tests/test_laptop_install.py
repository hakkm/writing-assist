"""Update activation and rollback safety, independent of network and GTK."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools.laptop_install import install, launcher, main


class LaptopInstallTests(unittest.TestCase):
    def test_failed_preparation_preserves_current(self):
        for failure in range(4):
            with self.subTest(step=failure), tempfile.TemporaryDirectory() as directory:
                root = Path(directory) / 'app'
                old = root / 'releases/old'
                old.mkdir(parents=True)
                (root / 'current').symlink_to(old)
                effects = [None] * failure + [subprocess.CalledProcessError(1, 'prepare')]
                with patch('tools.laptop_install.run', side_effect=effects):
                    with self.assertRaises(subprocess.CalledProcessError):
                        install(root, Path(directory)/'bin', Path(directory)/'apps', 'test-repo', 'main', '/usr/bin/python3')
                self.assertEqual((root / 'current').resolve(), old)
                self.assertEqual(list((root / 'releases').iterdir()), [old])

    def test_success_and_rollback(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            root = home / '.local/share/writing-assist'
            with patch('tools.laptop_install.run'), patch('builtins.print'):
                install(root, home/'.local/bin', home/'.local/share/applications', 'test-repo', 'main', '/usr/bin/python3')
                first = (root/'current').resolve()
                install(root, home/'.local/bin', home/'.local/share/applications', 'test-repo', 'main', '/usr/bin/python3')
                second = (root/'current').resolve()
                self.assertNotEqual(first, second)
                self.assertEqual((root/'previous').resolve(), first)
                with patch('tools.laptop_install.Path.home', return_value=home), patch.dict('os.environ', {'XDG_DATA_HOME': str(home/'.local/share')}):
                    self.assertEqual(main(['--rollback']), 0)
                self.assertEqual((root/'current').resolve(), first)
                self.assertEqual((root/'previous').resolve(), second)
                self.assertTrue((home/'.local/bin/writing-assist').stat().st_mode & 0o111)

    def test_launcher_preserves_arguments_and_handles_spaces(self):
        with tempfile.TemporaryDirectory(prefix='laptop space ') as directory:
            current = Path(directory)
            executable = current/'venv/bin/python'
            executable.parent.mkdir(parents=True)
            executable.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
            executable.chmod(0o755)
            script = current/'launch'
            script.write_text(launcher(current))
            result = subprocess.run(['sh', str(script), '--text', 'hello world'], capture_output=True, text=True, check=True)
            self.assertEqual(result.stdout.splitlines(), ['-m', 'writing_assist', '--text', 'hello world'])
