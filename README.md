# Writing Assist for Linux

A native **GTK4 / Libadwaita** writing assistant for Linux modeled after **Samsung Galaxy AI Keyboard — Writing Assist**, summonable from any app with a global keyboard shortcut.

## Features

All four Galaxy AI Writing Assist modes in a sleek, keyboard-driven floating popup:

1. **Spelling & Grammar** — Proofreads spelling, grammar, and punctuation with inline word-level diff highlights (red strikethrough → green correction) and a concise summary of fixes.
2. **Writing Style** — Rewrites text in 5 styles (**Professional**, **Casual**, **Social**, **Polite**, **Emojify**), either individually or **Compare All 5** at once.
3. **Summarize** — Condenses long text into **Standard**, **Detailed**, or **Bullet points** summaries with word-count reduction badges.
4. **Compose** — Drafts new text from a short prompt with selectable **Tone** (`Standard`, `Professional`, `Casual`, `Polite`), **Format** (`Standard`, `Email`, `Social post`, `Comment`), and **Length** (`Short`, `Medium`, `Long`), plus one-click handoff to **Check Grammar** or **Change Style**.

### Productivity & UX
- **English / French response language switcher (`Auto | EN | FR`)** in the top header bar (`Alt+L` to flip between EN & FR; auto-reruns when results are open).
- **Interactive Response Chooser**: switch between style variants or non-destructive **`+ Another`** takes (`Alt+1`–`Alt+9` / `Alt+←` `Alt+→`), toggle inline **Diff** (`Ctrl+D`) or **Edit** before applying, and switch between focused **Deck** view and **Compare List** view.
- **Wayland & X11 selection capture**: automatically grabs highlighted text (`wl-paste --primary` / `xclip` / `xsel`), falling back to the clipboard.
- **In-place replacement**: works out of the box on GNOME/KDE Wayland via `xdg-desktop-portal` (`RemoteDesktop` with persistent restore token), wlroots via `wtype`, and X11 via `xdotool`.
- **Warm daemon mode**: run with `--daemon` so global shortcut triggers open near-instantly.
- **Flexible AI backends**: built-in presets for **Ollama (local)**, **OpenAI**, **Google Gemini**, **OpenRouter**, **Groq**, and any custom OpenAI-compatible endpoint.

---

## Installation

### Quick Install Prompt (for AI Assistants)

Using Claude Code, Codex, Cursor, or another AI coding agent? Copy and paste this prompt to install and set up Writing Assist automatically:

```text
Install Writing Assist for Linux from https://github.com/hakkm/writing-assist.git:
1. Detect my Linux distro (Ubuntu/Debian, Fedora, or Arch) and desktop session (Wayland/X11, GNOME/KDE/wlroots).
2. Install the required system packages (GTK4, Libadwaita, PyGObject, wl-clipboard/xclip, python3-httpx, plus wtype/xdotool if needed for my compositor).
3. Clone https://github.com/hakkm/writing-assist.git into ~/writing-assist (or a clean folder) and install it with `pip install --user --no-build-isolation --no-deps -e .`.
4. If I'm on GNOME, register the global keyboard shortcut with `writing-assist install-shortcut --daemon` (ask me first if I want a custom keybinding instead of Super+Shift+W).
5. Run `writing-assist status` to verify everything works, and ask me if I want to configure a free Google Gemini AI Studio API key or local Ollama.
```

### 1. Install System Dependencies

Writing Assist uses system Python GTK4 / Libadwaita bindings (`PyGObject`) and Wayland/X11 clipboard tools.

**Ubuntu / Debian (GNOME):**
```bash
sudo apt update
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 wl-clipboard python3-httpx
```

**Fedora:**
```bash
sudo dnf install python3-gobject gtk4 libadwaita wl-clipboard python3-httpx
```

**Arch Linux:**
```bash
sudo pacman -S python-gobject gtk4 libadwaita wl-clipboard python-httpx
```

> **Optional paste helpers (for non-GNOME desktops):**
> - **GNOME / KDE Wayland**: in-place replacement works out of the box via `xdg-desktop-portal` (one-time permission prompt, remembered automatically).
> - **Sway / Hyprland (wlroots)**: install `wtype`.
> - **X11**: install `xdotool` and `xclip` (or `xsel`).

### 2. Clone & Install

```bash
git clone https://github.com/hakkm/writing-assist.git
cd writing-assist
```

**Option A — Install as a user command (recommended):**
```bash
pip install --user --no-build-isolation --no-deps -e .
```
Make sure `~/.local/bin` is in your `PATH`, then verify:
```bash
writing-assist status
```

**Option B — Run directly from the repository (no pip install needed):**
```bash
PYTHONPATH=src python3 -m writing_assist status
PYTHONPATH=src python3 -m writing_assist
```

### 3. Set Up the Global Keyboard Shortcut

#### GNOME (Ubuntu / Fedora)

Install the default `<Super><Shift>w` (`Super + Shift + W`) shortcut without overwriting your existing custom shortcuts:

```bash
# If installed via pip:
writing-assist install-shortcut

# Or from the cloned repo:
PYTHONPATH=src python3 -m writing_assist install-shortcut

# Optional: use a custom keybinding or warm --daemon mode:
PYTHONPATH=src python3 -m writing_assist install-shortcut --binding "<Alt><Shift>a" --daemon
```

To remove the shortcut later:
```bash
PYTHONPATH=src python3 -m writing_assist uninstall-shortcut
```

You can also configure or remove the shortcut directly from **Settings → Shortcut & Behavior** inside the app.

#### Other Desktops / Compositors (KDE, Hyprland, Sway, i3)

Bind your preferred global shortcut to:
```bash
writing-assist
```
Or with warm daemon mode:
```bash
writing-assist --daemon
```

---

## Configuring an AI Provider

Open **Settings** (`Ctrl+,` or the gear icon) to choose a preset and test your connection:

| Provider | Base URL | Example Model | API Key |
| --- | --- | --- | --- |
| **Ollama (Local)** | `http://localhost:11434/v1` | `llama3.2`, `qwen2.5:7b` | Not required |
| **OpenAI** | `https://api.openai.com/v1` | `gpt-4o-mini` | `OPENAI_API_KEY` or Settings |
| **Google Gemini** | `https://generativelanguage.googleapis.com/v1beta/openai` | `gemini-2.5-flash` | `GEMINI_API_KEY` or Settings |
| **OpenRouter** | `https://openrouter.ai/api/v1` | `openai/gpt-4o-mini` | `OPENROUTER_API_KEY` or Settings |
| **Groq** | `https://api.groq.com/openai/v1` | `llama-3.3-70b-versatile` | `GROQ_API_KEY` or Settings |

Configuration is saved to `~/.config/writing-assist/config.json` with `0600` permissions.

### Free Cloud Option: Google Gemini AI Studio API Key

If you don't want to run a local Ollama model, you can use **Google Gemini for free** with an API key from Google AI Studio:

1. Go to [Google AI Studio — API Keys](https://aistudio.google.com/apikey) and sign in with a Google account.
2. Click **Create API key** (the free tier works with `gemini-2.5-flash`, no credit card required).
3. Open Writing Assist **Settings** (`Ctrl+,`), pick **Google Gemini** from the Provider dropdown, paste your API key, and click **Test Connection → Save**.
   - Alternatively, export it in your shell profile:
     ```bash
     export GEMINI_API_KEY="your-api-key-here"
     ```

---

## Keyboard Shortcuts Inside the Popup

| Shortcut | Action |
| --- | --- |
| `Ctrl+Enter` | Run active mode (Grammar / Style / Summarize / Compose) |
| `Alt+L` | Quick-toggle response language between **EN** and **FR** |
| `Alt+1` … `Alt+9` | Choose response option 1–9 |
| `Alt+←` / `Alt+→` | Previous / next response option |
| `Ctrl+R` | Generate `+ Another` variation without losing current options |
| `Ctrl+D` | Toggle inline word-level diff preview |
| `Ctrl+Shift+Enter` | Replace / Insert with the currently chosen response |
| `Ctrl+Shift+C` | Copy currently chosen response to clipboard |
| `Ctrl+1` … `Ctrl+4` | Switch between Grammar, Writing Style, Summarize, and Compose |
| `Ctrl+,` | Open Settings |
| `Esc` | Close / hide window |

---

## Development & Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```
