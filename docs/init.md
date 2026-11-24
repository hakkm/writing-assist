# Agent initialization

Run `tools/pre_task.sh` before each agent session. Configure the agent runtime's
pre-task command to this absolute repository path; AGENTS.md alone does not install
a runtime hook. The hook changes to the repository root and uses `exec`, preserving
Python's failure exit code. CI's `agent` job depends on successful `init`; warnings
allow work, any failure exits 1. Report write failures also exit nonzero.

Install Python >=3.10, the project dependencies, and the init checker dependency
`packaging` beforehand (`python3 -m pip install . packaging`). Installation may use
the network; initialization never does. No LLM, provider, UI window, or test suite is invoked by a probe. The desktop probe invokes only the current Python interpreter with a two-second timeout. Init only reads local metadata, environment presence,
and workbench files, then replaces `init_report.json`.

| Probe | Severity on problem | Fix |
| --- | --- | --- |
| runtime | fail | Use Python >=3.10, matching pyproject.toml. |
| dependencies | fail | Install the runtime requirements listed in pyproject.toml (currently httpx>=0.24.0) and packaging for PEP 440 comparison. Unsupported requirement syntax fails closed; extend the checker when dependency syntax changes. |
| test_command | fail | Restore the AGENTS.md test command, python3 on PATH, stdlib unittest, src/writing_assist and at least one tests/test_*.py file. |
| required_env | pass | No variables are required for offline work. Optional provider key names are WRITING_ASSIST_API_KEY, OPENAI_API_KEY, GEMINI_API_KEY, OPENROUTER_API_KEY and GROQ_API_KEY. Only presence is reported; values and user config are never read into the report. |
| state_freshness | fail for missing/invalid files; warn for age | Restore valid agent_state.json (string active_task_id/next_action, list touched_files/assumptions/blockers) and list task_board.json. Review state older than seven days or dated over five minutes ahead, then update it through normal workbench maintenance. Init never touches these files. |
| desktop | fail | Install `python3-gi gir1.2-gtk-4.0 gir1.2-adw-1` with apt. The probe imports gi, requires Gtk 4.0 and Adw 1, and loads both namespaces without opening a display. Use `/usr/bin/python3` or a venv created with `--system-site-packages`. CI installs these packages and exposes Ubuntu system dist-packages to its Python. |
| any probe exception or duration >3 seconds | fail | Check its local inputs or investigate filesystem/metadata latency. Exception details are sanitized to avoid leaking file contents. |

The resolvability probe checks prerequisites; it does not execute tests. Run the
actual acceptance command separately:

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

The project lists optional dev tools pytest/ruff and build tooling setuptools>=68;
these are not needed for the unittest gate and are not runtime dependency gates.

The machine-readable contract is [tools/init_report.schema.json](../tools/init_report.schema.json),
next to the script. The root report contains schema_version (1), timestamp (UTC
ISO 8601), repo_paths, test_command, and probes. Every probe returns `(name, status, detail)`, serialized as
an object; status is pass, warn or fail. No elapsed time, environment values,
absolute user paths, or exception messages are stored. With unchanged inputs,
consecutive reports are identical except timestamp (including across warning
states); crossing the freshness threshold deliberately changes the result.

For a dry run, time each probe independently using `time.perf_counter()` and
compare two reports after removing timestamp. Timing is intentionally outside the
report. A duration failure is detected after a local probe returns, not a hard
interrupt of blocked filesystem I/O. Keep init on a responsive local filesystem.

## Missing GTK namespace at startup

`ValueError: Namespace Gtk not available` means the Python GI bridge was found but GTK 4 introspection data could not load. Install the native dependencies on the machine running the app:

```sh
sudo apt update
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
./tools/pre_task.sh
PYTHONPATH=src /usr/bin/python3 -m writing_assist
```

The app now checks native dependencies before importing the UI, prints actionable errors to stderr, and exits 1. This is a failure, never a successful fallback. CLI help/version/status remain usable without GTK. A working graphical session is still necessary to open the app; the agent dependency probe does not require display access. GUI startup separately checks `Gtk.init_check()` in the bounded subprocess and exits 1 before creating the application if no usable display is available. Clipboard helpers such as wl-clipboard are optional and checked by `status`.

What to read next: Lesson 36 for scope contracts using `repo_paths`; Lesson 37 for runtime feedback consuming `test_command`; Lesson 38 for the verification gate depending on passing probes.

A VPS with no display server can run development checks but cannot show this native desktop application. Run it on the local Linux desktop where you want clipboard integration and shortcuts, or use a configured remote desktop. Remote desktop shortcuts and clipboard capture apply to that remote session. Setting DISPLAY alone does not create a display server.
