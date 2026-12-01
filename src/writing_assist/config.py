"""Configuration management and provider presets for Writing Assist."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ProviderPreset:
    """Built-in configuration defaults for an OpenAI-compatible or Ollama provider."""

    id: str
    label: str
    base_url: str
    default_model: str
    requires_api_key: bool
    env_var: str | None = None
    suggested_models: tuple[str, ...] = ()


PROVIDER_PRESETS: dict[str, ProviderPreset] = {
    "openai": ProviderPreset(
        id="openai",
        label="OpenAI",
        base_url="https://api.openai.com/v1",
        default_model="gpt-4o-mini",
        requires_api_key=True,
        env_var="OPENAI_API_KEY",
        suggested_models=("gpt-4o-mini", "gpt-4.1-mini", "gpt-4o"),
    ),
    "gemini": ProviderPreset(
        id="gemini",
        label="Google Gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        default_model="gemini-2.5-flash",
        requires_api_key=True,
        env_var="GEMINI_API_KEY",
        suggested_models=("gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash"),
    ),
    "openrouter": ProviderPreset(
        id="openrouter",
        label="OpenRouter",
        base_url="https://openrouter.ai/api/v1",
        default_model="openai/gpt-4o-mini",
        requires_api_key=True,
        env_var="OPENROUTER_API_KEY",
        suggested_models=(
            "openai/gpt-4o-mini",
            "google/gemini-2.5-flash",
            "anthropic/claude-3.5-haiku",
        ),
    ),
    "groq": ProviderPreset(
        id="groq",
        label="Groq",
        base_url="https://api.groq.com/openai/v1",
        default_model="llama-3.3-70b-versatile",
        requires_api_key=True,
        env_var="GROQ_API_KEY",
        suggested_models=("llama-3.3-70b-versatile", "llama-3.1-8b-instant"),
    ),
    "ollama": ProviderPreset(
        id="ollama",
        label="Ollama (Local)",
        base_url="http://localhost:11434/v1",
        default_model="llama3.2",
        requires_api_key=False,
        env_var=None,
        suggested_models=("llama3.2", "qwen2.5:7b", "gemma3:4b", "mistral"),
    ),
    "custom": ProviderPreset(
        id="custom",
        label="Custom (OpenAI-compatible)",
        base_url="http://localhost:8080/v1",
        default_model="local-model",
        requires_api_key=False,
        env_var=None,
        suggested_models=(),
    ),
}

DEFAULT_SHORTCUT = "<Super><Shift>w"
DEFAULT_THEME = "system"
THEME_OPTIONS: tuple[tuple[str, str], ...] = (
    ("system", "System"),
    ("light", "Light"),
    ("dark", "Dark"),
)
_VALID_THEMES = frozenset(theme_id for theme_id, _ in THEME_OPTIONS)


def normalize_theme(theme: str | None) -> str:
    """Return a valid theme identifier ('system', 'light', or 'dark')."""
    if not isinstance(theme, str):
        return DEFAULT_THEME
    cleaned = theme.strip().lower()
    return cleaned if cleaned in _VALID_THEMES else DEFAULT_THEME


@dataclass(frozen=True)
class UserProfile:
    """User details optionally shared with Compose mode for personalized drafts."""

    name: str = ""
    role: str = ""
    organization: str = ""
    sign_off: str = ""
    context: str = ""

    def has_details(self) -> bool:
        """Return True when at least one profile field contains non-whitespace text."""
        return any(
            value.strip()
            for value in (
                self.name,
                self.role,
                self.organization,
                self.sign_off,
                self.context,
            )
        )


@dataclass
class AppConfig:
    """Persistent user configuration for Writing Assist."""

    provider: str = "ollama"
    base_url: str = "http://localhost:11434/v1"
    api_key: str = ""
    model: str = "llama3.2"
    temperature: float = 0.3
    timeout_seconds: float = 45.0
    default_mode: str = "grammar"
    response_language: str = "auto"  # "auto" | "en" | "fr"
    theme: str = DEFAULT_THEME  # "system" | "light" | "dark"
    auto_capture_selection: bool = True
    auto_run_grammar: bool = False
    auto_paste_on_replace: bool = True
    restore_clipboard_after_replace: bool = True
    paste_focus_delay_ms: int = 220
    portal_restore_token: str = ""
    shortcut_binding: str = DEFAULT_SHORTCUT
    use_profile_in_compose: bool = True
    user_name: str = ""
    user_role: str = ""
    user_organization: str = ""
    user_sign_off: str = ""
    user_context: str = ""

    def __post_init__(self) -> None:
        self.theme = normalize_theme(self.theme)

    def get_user_profile(self) -> UserProfile:
        """Return the configured UserProfile with whitespace trimmed."""
        return UserProfile(
            name=self.user_name.strip(),
            role=self.user_role.strip(),
            organization=self.user_organization.strip(),
            sign_off=self.user_sign_off.strip(),
            context=self.user_context.strip(),
        )

    def get_preset(self) -> ProviderPreset:
        """Return the matching ProviderPreset, falling back to custom."""
        return PROVIDER_PRESETS.get(self.provider, PROVIDER_PRESETS["custom"])

    def apply_preset(self, provider_id: str) -> None:
        """Switch provider preset and update base_url and default model."""
        preset = PROVIDER_PRESETS.get(provider_id, PROVIDER_PRESETS["custom"])
        self.provider = preset.id
        self.base_url = preset.base_url
        self.model = preset.default_model

    def resolve_api_key(self) -> str:
        """Return configured API key, falling back to environment variables."""
        if self.api_key.strip():
            return self.api_key.strip()
        override = os.environ.get("WRITING_ASSIST_API_KEY", "").strip()
        if override:
            return override
        preset = self.get_preset()
        if preset.env_var:
            return os.environ.get(preset.env_var, "").strip()
        return ""

    def validate_ready(self) -> str | None:
        """Return an error message if required provider config is missing, else None."""
        if not self.base_url.strip():
            return "API Base URL is empty. Open Settings to configure a provider."
        if not self.model.strip():
            return "Model name is empty. Open Settings to choose a model."
        preset = self.get_preset()
        if preset.requires_api_key and not self.resolve_api_key():
            env_hint = f" or set {preset.env_var}" if preset.env_var else ""
            return (
                f"API key required for {preset.label}. "
                f"Add it in Settings{env_hint}."
            )
        return None


def get_config_dir() -> Path:
    """Return XDG config directory for writing-assist."""
    xdg_home = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_home) if xdg_home else Path.home() / ".config"
    return base / "writing-assist"


def get_config_path() -> Path:
    """Return path to config.json."""
    return get_config_dir() / "config.json"


def _detect_initial_config() -> AppConfig:
    """Pick a helpful default preset on first run based on available env vars."""
    if os.environ.get("OPENAI_API_KEY"):
        cfg = AppConfig()
        cfg.apply_preset("openai")
        return cfg
    if os.environ.get("GEMINI_API_KEY"):
        cfg = AppConfig()
        cfg.apply_preset("gemini")
        return cfg
    if os.environ.get("OPENROUTER_API_KEY"):
        cfg = AppConfig()
        cfg.apply_preset("openrouter")
        return cfg
    if os.environ.get("GROQ_API_KEY"):
        cfg = AppConfig()
        cfg.apply_preset("groq")
        return cfg
    return AppConfig()


def load_config(path: Path | None = None) -> AppConfig:
    """Load AppConfig from disk, or return smart defaults if not yet created."""
    config_path = path or get_config_path()
    if not config_path.exists():
        return _detect_initial_config()

    try:
        raw: dict[str, Any] = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _detect_initial_config()

    defaults = asdict(AppConfig())
    filtered = {k: v for k, v in raw.items() if k in defaults}
    defaults.update(filtered)
    return AppConfig(**defaults)


def save_config(config: AppConfig, path: Path | None = None) -> Path:
    """Persist AppConfig to disk with user-only permissions (0600)."""
    config_path = path or get_config_path()
    config_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(asdict(config), indent=2) + "\n"
    config_path.write_text(payload, encoding="utf-8")
    try:
        os.chmod(config_path, 0o600)
    except OSError:
        pass
    return config_path
