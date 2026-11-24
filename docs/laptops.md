# Develop on the VPS, run on both laptops

The VPS holds the development checkout. Each Linux laptop installs an independent desktop copy from GitHub. No development commits are needed on the laptops. Settings and API keys stay in each laptop's `~/.config/writing-assist/config.json`.

## One-time setup on each laptop

For Ubuntu/Debian:

```sh
sudo apt update
sudo apt install git python3-venv python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 wl-clipboard
```

Download the repository into a temporary bootstrap directory, then install:

```sh
bootstrap_dir=$(mktemp -d)
git clone https://github.com/hakkm/writing-assist.git "$bootstrap_dir/repo"
/usr/bin/python3 "$bootstrap_dir/repo/tools/laptop_install.py"
```

These commands work after the installer has been committed and pushed to GitHub. For a private repository, authenticate Git on each laptop or use the SSH URL for both clone and `--repo git@github.com:hakkm/writing-assist.git` during installation. No credentials are embedded in the installer.

Open **Writing Assist** from the desktop application menu. If `~/.local/bin` is on PATH, the `writing-assist` command also works. Otherwise use its full path or add that directory to your shell's PATH.

Register the GNOME shortcut once with this stable launcher path:

```sh
"$HOME/.local/bin/writing-assist" install-shortcut --cmd "$HOME/.local/bin/writing-assist"
```

Other desktops can bind a shortcut to the same absolute path. Installation does not change desktop keybindings automatically.

## Routine updates

On the VPS, finish tests, then commit and push the changes you want to distribute. The laptops can only receive pushed changes; uncommitted VPS edits are not distributed.

On either laptop:

```sh
"$HOME/.local/bin/writing-assist-update"
```

Close the running app and reopen it to use the updated version. A daemon instance must also be stopped before reopening. Updates are explicit, rather than a background task that interrupts writing.

The updater follows `main` by default. Use `writing-assist-update --ref <branch-or-tag>` to select another published branch or tag. The selection is remembered. Every update prepares a separate virtual environment with system GI access, installs Python dependencies, and checks GTK/Libadwaita without needing a display. Only then does it switch the current release symlink. Dependency installation needs network access. Git and pip commands have five-minute timeouts and propagate failures. A failed preparation keeps the active release.

Undo an update:

```sh
"$HOME/.local/bin/writing-assist-update" --rollback
```

Close and reopen the app after rollback. Releases are retained under `~/.local/share/writing-assist/releases` (or `$XDG_DATA_HOME/writing-assist/releases`); no automatic cleanup runs. This is a developer distribution workflow, not a signed release/update service. Both laptops run locally, so shortcuts and text selection work in their own desktop sessions. CI on the VPS/GitHub does not require a display server.
