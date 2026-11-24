"""Offline, bounded checks of native UI dependencies without opening a window."""
from __future__ import annotations

import subprocess
import sys

INSTALL_HINT = ('On Ubuntu/Debian run: sudo apt install python3-gi '
                'gir1.2-gtk-4.0 gir1.2-adw-1. Use the system Python '
                '(/usr/bin/python3), or a venv with --system-site-packages.')


def check_ui_dependencies(*, require_display: bool = False) -> tuple[str, str, str]:
    script = '''
import sys
try:
    import gi
except ImportError:
    sys.exit(10)
try:
    gi.require_version("Gtk", "4.0")
    from gi.repository import Gtk
except (ImportError, ValueError):
    sys.exit(11)
try:
    gi.require_version("Adw", "1")
    from gi.repository import Adw
except (ImportError, ValueError):
    sys.exit(12)
'''
    if require_display:
        script += '\nfrom gi.repository import Gdk\nif not Gtk.init_check() or Gdk.Display.get_default() is None:\n    sys.exit(13)\n'
    try:
        result = subprocess.run([sys.executable, '-c', script],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                timeout=2, check=False)
    except subprocess.TimeoutExpired:
        return ('desktop', 'fail', 'GTK dependency probe timed out after 2 seconds. Check local GI installation.')
    except OSError:
        return ('desktop', 'fail', 'Could not start the Python GTK dependency probe.')
    reason = {10: 'PyGObject (gi) is missing.',
              11: 'GTK 4 namespace is unavailable or cannot be loaded.',
              12: 'Libadwaita 1 namespace is unavailable or cannot be loaded.'}
    if result.returncode == 13:
        return ('desktop', 'fail',
                'No usable graphical display. This native desktop app cannot open in a headless VPS session. '
                'Run it in your local Linux desktop session, or connect to an actual remote desktop. '
                'Global shortcuts and selection capture operate on the desktop where the app runs.')
    if result.returncode:
        return ('desktop', 'fail', reason.get(result.returncode, 'Native UI dependency check failed.') + ' ' + INSTALL_HINT)
    return ('desktop', 'pass', 'PyGObject, GTK 4 and Libadwaita 1 load successfully; no display required.')
