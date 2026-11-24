# Writing Assist for Linux

A native **GTK4 / Libadwaita** writing assistant for Linux modeled after **Samsung Galaxy AI Keyboard — Writing Assist**, summonable from any app with a global keyboard shortcut.

## Features (v0.1)

All four Galaxy AI Writing Assist modes in a sleek, keyboard-driven floating popup:

1. **Spelling & Grammar** — Proofreads spelling, grammar, and punctuation with inline word-level diff highlights (red strikethrough → green correction), a concise summary of fixes, and one-click **Copy** or **Replace**.
2. **Writing Style** — Rewrites text in the 5 Galaxy AI styles (**Professional**, **Casual**, **Social**, **Polite**, **Emojify**), either individually for speed or **Compare All 5** stacked side-by-side with your original text.
3. **Summarize** — Condenses long text into **Standard**, **Detailed**, or **Bullet points** summaries.
4. **Compose** — Drafts new text from a short prompt with selectable **Tone** (`Standard`, `Professional`, `Casual`, `Polite`), **Format** (`Standard`, `Email`, `Social post`, `Comment`), and **Length** (`Short`, `Medium`, `Long`), plus one-click handoff to **Check Grammar** or **Change Style**.

### Linux Desktop Integration
- **Wayland & X11 selection capture**: automatically grabs currently highlighted text (`wl-paste --primary` / `xclip` / `xsel`), falling back to your clipboard.
- **Global shortcut**: one-command GNOME custom keybinding installer (`<Super><Shift>w` by default) that safely preserves existing custom shortcuts.
- **Single-instance / daemon mode**: run with `--daemon` so subsequent shortcut triggers open almost instantaneously.
- **Flexible AI backends**: built-in presets for **OpenAI**, **Google Gemini**, **OpenRouter**, **Groq**, **Ollama (local)**, and any custom OpenAI-compatible endpoint.

## Requirements (Ubuntu / Debian GNOME)

System packages (usually pre-installed on Ubuntu GNOME):

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 wl-clipboard
```

Optional:
- For **automatic in-place paste** when clicking **Replace / Insert**:
  - Wayland: install `wtype` (wlroots) or `ydotool` (GNOME Wayland)
  - X11: install `xdotool` (and `xclip` or `xsel`)
  - Without these tools, **Replace** copies the result to your clipboard and closes the popup so `Ctrl+V` pastes immediately.

## Using two laptops

Develop on the VPS and install local desktop copies on both laptops. See [laptop setup and updates](docs/laptops.md) for one-time installation, the update command, and rollback.

## Quick Start

Run directly from this repository (uses system Python so `python3-gi` works out of the box):

```bash
# Check detected Linux session, clipboard tools, AI config, and shortcut status
PYTHONPATH=src python3 -m writing_assist status

# Launch the popup UI
PYTHONPATH=src python3 -m writing_assist

# Or open directly in a specific mode with sample text
PYTHONPATH=src python3 -m writing_assist --mode grammar --text "i cant beleive how fast this is"
```

Or install into your user environment (editable):

```bash
pip install --user --no-build-isolation --no-deps -e .
writing-assist status
```

## Global Keyboard Shortcut

### GNOME (Ubuntu / Fedora)

Register `<Super><Shift>w` (Super + Shift + W):

```bash
PYTHONPATH=src python3 -m writing_assist install-shortcut
# Or choose a custom binding:
PYTHONPATH=src python3 -m writing_assist install-shortcut --binding "<Alt><Shift>a"
```

You can also install, change, or remove the shortcut directly from **Settings → Shortcut & Behavior** inside the app, or remove it from the CLI:

```bash
PYTHONPATH=src python3 -m writing_assist uninstall-shortcut
```

### Other Desktops / Compositors (KDE, Hyprland, Sway, i3)

Bind your preferred shortcut to:

```bash
writing-assist
```

(or `writing-assist --mode grammar` / `--mode style` / `--mode summarize` / `--mode compose`).

## Configuring an AI Provider

Open **Settings** (`Ctrl+,` or the gear button) to pick a preset and test your connection:

| Provider | Base URL | Example Model | API Key |
| --- | --- | --- | --- |
| **Ollama (Local)** | `http://localhost:11434/v1` | `llama3.2`, `qwen2.5:7b` | Not required |
| **OpenAI** | `https://api.openai.com/v1` | `gpt-4o-mini` | `OPENAI_API_KEY` or Settings |
| **Google Gemini** | `https://generativelanguage.googleapis.com/v1beta/openai` | `gemini-2.5-flash` | `GEMINI_API_KEY` or Settings |
| **OpenRouter** | `https://openrouter.ai/api/v1` | `openai/gpt-4o-mini` | `OPENROUTER_API_KEY` or Settings |
| **Groq** | `https://api.groq.com/openai/v1` | `llama-3.3-70b-versatile` | `GROQ_API_KEY` or Settings |

Config is stored at `~/.config/writing-assist/config.json` with `0600` permissions.

## Keyboard Shortcuts Inside the Popup

| Shortcut | Action |
| --- | --- |
| `Ctrl+Enter` | Run active mode (Grammar / Style / Summarize / Compose) |
| `Ctrl+1` … `Ctrl+4` | Switch between Grammar, Writing Style, Summarize, and Compose |
| `Ctrl+Shift+C` | Copy primary result to clipboard |
| `Ctrl+,` | Open Settings |
| `Esc` | Close / hide window |

## Development & Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```
