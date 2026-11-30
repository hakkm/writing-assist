"""Global keyboard shortcut registration for GNOME (and guidance for other desktops)."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import shutil
import subprocess
import sys

GNOME_MEDIA_KEYS_SCHEMA = "org.gnome.settings-daemon.plugins.media-keys"
GNOME_CUSTOM_KEY_SCHEMA = (
    "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding"
)
WRITING_ASSIST_SLOT = (
    "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/writing-assist/"
)


@dataclass(frozen=True)
class ShortcutStatus:
    """Current GNOME global shortcut registration state."""

    supported: bool
    installed: bool
    binding: str
    command: str
    message: str


def default_launch_command(*, daemon: bool = False) -> str:
    """Resolve the best command to launch Writing Assist from a desktop shortcut."""
    binary = shutil.which("writing-assist")
    if binary:
        base = binary
    else:
        # Fallback: launch directly from this checkout without needing global PATH install
        repo_src = Path(__file__).resolve().parent.parent
        base = f"env PYTHONPATH={repo_src} {sys.executable} -m writing_assist"
    return f"{base} --daemon" if daemon else base


def parse_gsettings_list(raw: str) -> list[str]:
    """Parse a GVariant string array like "['a', 'b']" or "@as []"."""
    cleaned = raw.strip()
    if cleaned.startswith("@as "):
        cleaned = cleaned[4:].strip()
    if not cleaned:
        return []
    try:
        parsed = ast.literal_eval(cleaned)
        if isinstance(parsed, list):
            return [str(item) for item in parsed]
    except (ValueError, SyntaxError):
        pass
    return []


def format_gsettings_list(items: list[str]) -> str:
    """Format a Python string list as a GVariant array for gsettings."""
    if not items:
        return "@as []"
    escaped = [item.replace("\\", "\\\\").replace("'", "\\'") for item in items]
    return "[" + ", ".join(f"'{item}'" for item in escaped) + "]"


def _gsettings(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["gsettings", *args],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )


def get_gnome_shortcut_status() -> ShortcutStatus:
    """Inspect whether the Writing Assist GNOME custom keybinding is registered."""
    if not shutil.which("gsettings"):
        return ShortcutStatus(
            supported=False,
            installed=False,
            binding="",
            command="",
            message="gsettings not found (non-GNOME desktop).",
        )

    res = _gsettings("get", GNOME_MEDIA_KEYS_SCHEMA, "custom-keybindings")
    if res.returncode != 0:
        return ShortcutStatus(
            supported=False,
            installed=False,
            binding="",
            command="",
            message=res.stderr.strip() or "GNOME media-keys schema unavailable.",
        )

    slots = parse_gsettings_list(res.stdout)
    if WRITING_ASSIST_SLOT not in slots:
        return ShortcutStatus(
            supported=True,
            installed=False,
            binding="",
            command="",
            message="GNOME shortcut is not installed yet.",
        )

    path_schema = f"{GNOME_CUSTOM_KEY_SCHEMA}:{WRITING_ASSIST_SLOT}"
    binding_res = _gsettings("get", path_schema, "binding")
    cmd_res = _gsettings("get", path_schema, "command")
    binding = binding_res.stdout.strip().strip("'")
    command = cmd_res.stdout.strip().strip("'")
    return ShortcutStatus(
        supported=True,
        installed=True,
        binding=binding,
        command=command,
        message=f"Installed on GNOME ({binding}).",
    )


def install_gnome_shortcut(
    binding: str = "<Super><Shift>w",
    command: str | None = None,
    name: str = "Writing Assist",
    *,
    daemon: bool = False,
) -> ShortcutStatus:
    """Register or update the Writing Assist custom keybinding in GNOME Settings."""
    resolved_cmd = command or default_launch_command(daemon=daemon)
    if not shutil.which("gsettings"):
        return ShortcutStatus(
            supported=False,
            installed=False,
            binding=binding,
            command=resolved_cmd,
            message=(
                "gsettings is not available. Bind your desktop shortcut manually to: "
                f"{resolved_cmd}"
            ),
        )

    cmd = resolved_cmd
    res = _gsettings("get", GNOME_MEDIA_KEYS_SCHEMA, "custom-keybindings")
    if res.returncode != 0:
        return ShortcutStatus(
            supported=False,
            installed=False,
            binding=binding,
            command=cmd,
            message=res.stderr.strip() or "Failed to read GNOME custom-keybindings.",
        )

    slots = parse_gsettings_list(res.stdout)
    if WRITING_ASSIST_SLOT not in slots:
        slots.append(WRITING_ASSIST_SLOT)
        set_list = _gsettings(
            "set",
            GNOME_MEDIA_KEYS_SCHEMA,
            "custom-keybindings",
            format_gsettings_list(slots),
        )
        if set_list.returncode != 0:
            return ShortcutStatus(
                supported=True,
                installed=False,
                binding=binding,
                command=cmd,
                message=set_list.stderr.strip() or "Failed to register custom-keybinding slot.",
            )

    path_schema = f"{GNOME_CUSTOM_KEY_SCHEMA}:{WRITING_ASSIST_SLOT}"
    for key, val in (("name", name), ("command", cmd), ("binding", binding)):
        step = _gsettings("set", path_schema, key, val)
        if step.returncode != 0:
            return ShortcutStatus(
                supported=True,
                installed=False,
                binding=binding,
                command=cmd,
                message=step.stderr.strip() or f"Failed to set shortcut {key}.",
            )

    return ShortcutStatus(
        supported=True,
        installed=True,
        binding=binding,
        command=cmd,
        message=f"Registered GNOME shortcut {binding} -> {cmd}",
    )


def uninstall_gnome_shortcut() -> ShortcutStatus:
    """Remove only the Writing Assist keybinding entry from GNOME Settings."""
    if not shutil.which("gsettings"):
        return ShortcutStatus(
            supported=False,
            installed=False,
            binding="",
            command="",
            message="gsettings not found.",
        )

    res = _gsettings("get", GNOME_MEDIA_KEYS_SCHEMA, "custom-keybindings")
    if res.returncode != 0:
        return ShortcutStatus(
            supported=False,
            installed=False,
            binding="",
            command="",
            message=res.stderr.strip() or "Failed to read GNOME custom-keybindings.",
        )

    slots = [s for s in parse_gsettings_list(res.stdout) if s != WRITING_ASSIST_SLOT]
    set_list = _gsettings(
        "set",
        GNOME_MEDIA_KEYS_SCHEMA,
        "custom-keybindings",
        format_gsettings_list(slots),
    )
    if set_list.returncode != 0:
        return ShortcutStatus(
            supported=True,
            installed=True,
            binding="",
            command="",
            message=set_list.stderr.strip() or "Failed to update GNOME custom-keybindings.",
        )

    path_schema = f"{GNOME_CUSTOM_KEY_SCHEMA}:{WRITING_ASSIST_SLOT}"
    _gsettings("reset-recursively", path_schema)
    return ShortcutStatus(
        supported=True,
        installed=False,
        binding="",
        command="",
        message="Removed Writing Assist GNOME shortcut.",
    )
