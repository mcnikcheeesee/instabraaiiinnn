from __future__ import annotations

import os
from pathlib import Path

import yaml
from dotenv import dotenv_values
from pydantic import BaseModel

_ENV_FIELDS = {
    "GEMINI_API_KEY": "gemini_api_key",
    "GEMINI_API_KEY_2": "gemini_api_key_2",
    "GEMINI_API_KEYS": "gemini_api_keys",
    "GROQ_API_KEY": "groq_api_key",
    "OBSIDIAN_VAULT_PATH": "obsidian_vault_path",
    "INSTAFLOW_COOKIES_BROWSER": "cookies_browser",
    "INSTAFLOW_GEMINI_MODEL": "gemini_model",
    "INSTAFLOW_GROQ_MODEL": "groq_model",
    "INSTAFLOW_HOST": "host",
    "INSTAFLOW_PORT": "port",
    "INSTAFLOW_DELETE_DOWNLOAD_CACHE": "delete_download_cache",
    "INSTAFLOW_DISCARD_VIDEO": "discard_video_attachment",
    "INSTAFLOW_MAX_FRAMES": "max_frames",
    "INSTAFLOW_DATABASE": "database_path",
    "INSTAFLOW_CONFIG": "config_path",
    "INSTAFLOW_INGEST_TOKEN": "ingest_token",
    "INSTAFLOW_ICLOUD_INBOX": "icloud_inbox_path",
    "INSTAFLOW_COOKIES_FILE": "cookies_file",
}

_YAML_FIELDS = {
    "vault_path": "obsidian_vault_path",
    "obsidian_vault_path": "obsidian_vault_path",
    "cookies_browser": "cookies_browser",
    "cookies_file": "cookies_file",
    "gemini_model": "gemini_model",
    "groq_model": "groq_model",
    "host": "host",
    "port": "port",
    "delete_download_cache": "delete_download_cache",
    "discard_video_attachment": "discard_video_attachment",
    "max_frames": "max_frames",
    "database_path": "database_path",
    "gemini_api_key": "gemini_api_key",
    "gemini_api_key_2": "gemini_api_key_2",
    "gemini_api_keys": "gemini_api_keys",
    "groq_api_key": "groq_api_key",
    "ingest_token": "ingest_token",
    "icloud_inbox_path": "icloud_inbox_path",
}

_BOOL_FIELDS = {"delete_download_cache", "discard_video_attachment"}
_INT_FIELDS = {"port", "max_frames"}


class Settings(BaseModel):
    gemini_api_key: str = ""
    gemini_api_key_2: str = ""
    gemini_api_keys: str = ""
    groq_api_key: str = ""
    obsidian_vault_path: str = ""
    cookies_browser: str = "chrome"
    cookies_file: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    groq_model: str = "whisper-large-v3-turbo"
    host: str = "0.0.0.0"
    port: int = 8787
    delete_download_cache: bool = True
    discard_video_attachment: bool = False
    max_frames: int = 3
    database_path: str = ""
    config_path: str = ""
    ingest_token: str = ""
    icloud_inbox_path: str = ""


def repo_root() -> Path:
    """Directory that contains templates/ and pyproject.toml.

    Entrypoints resolve templates from here, including after an editable install.
    """
    override = os.environ.get("INSTAFLOW_ROOT")
    if override:
        return Path(override).expanduser().resolve()
    here = Path(__file__).resolve()
    for candidate in [here.parent, *here.parents]:
        if (candidate / "pyproject.toml").is_file() and (candidate / "templates" / "post.md.j2").is_file():
            return candidate
    cwd = Path.cwd()
    if (cwd / "templates" / "post.md.j2").is_file():
        return cwd
    raise FileNotFoundError(
        "InstaFlow templates/post.md.j2 was not found. Set INSTAFLOW_ROOT to the repo."
    )


def templates_dir() -> Path:
    override = os.environ.get("INSTAFLOW_TEMPLATES_DIR")
    if override:
        return Path(override).expanduser().resolve()
    return repo_root() / "templates"


def _coerce(field: str, value: object) -> object:
    if value is None:
        return None
    if field in _BOOL_FIELDS:
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in {"1", "true", "yes", "on"}
    if field in _INT_FIELDS:
        return int(value)
    return str(value)


def _read_yaml(path: Path) -> dict[str, object]:
    if not path.is_file():
        return {}
    loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(loaded, dict):
        raise ValueError(f"Config file must be a mapping: {path}")
    mapped: dict[str, object] = {}
    for key, value in loaded.items():
        field = _YAML_FIELDS.get(str(key))
        if field is None or value is None:
            continue
        mapped[field] = _coerce(field, value)
    return mapped


def load_settings() -> Settings:
    """Env vars win, then .env, then config.yaml, then defaults."""
    root = repo_root()
    values: dict[str, object] = {}
    config_name = os.environ.get("INSTAFLOW_CONFIG") or ""
    config_file = Path(config_name).expanduser() if config_name else root / "config.yaml"
    if not config_file.is_absolute():
        config_file = root / config_file
    values.update(_read_yaml(config_file))

    env_file = root / ".env"
    if env_file.is_file():
        for key, raw in dotenv_values(env_file).items():
            field = _ENV_FIELDS.get(key)
            if field and raw is not None and raw != "":
                values[field] = _coerce(field, raw)

    for key, field in _ENV_FIELDS.items():
        raw = os.environ.get(key)
        if raw is not None and raw != "":
            values[field] = _coerce(field, raw)

    settings = Settings(**values)
    vault = settings.obsidian_vault_path.strip()
    if not vault:
        vault_path = root / "vault"
    else:
        vault_path = Path(vault).expanduser()
        if not vault_path.is_absolute():
            vault_path = root / vault_path
    database = settings.database_path.strip()
    if not database:
        database_path = root / "data" / "instaflow.db"
    else:
        database_path = Path(database).expanduser()
        if not database_path.is_absolute():
            database_path = root / database_path
    icloud_inbox = settings.icloud_inbox_path.strip()
    resolved_icloud = str(Path(icloud_inbox).expanduser().resolve()) if icloud_inbox else ""
    cookies_file = settings.cookies_file.strip()
    resolved_cookies_file = str(Path(cookies_file).expanduser().resolve()) if cookies_file else ""
    return settings.model_copy(
        update={
            "obsidian_vault_path": str(vault_path.resolve()),
            "database_path": str(database_path.resolve()),
            "icloud_inbox_path": resolved_icloud,
            "cookies_file": resolved_cookies_file,
        }
    )


def vault_path(settings: Settings) -> Path:
    return Path(settings.obsidian_vault_path)


def database_path(settings: Settings) -> Path:
    return Path(settings.database_path)


def work_root(settings: Settings) -> Path:
    return database_path(settings).parent / "work"


def gemini_keys(settings: Settings) -> list[str]:
    """Return deduplicated non-empty Gemini API keys in priority order."""
    raw_items: list[str] = [settings.gemini_api_key, settings.gemini_api_key_2]
    if settings.gemini_api_keys:
        raw_items.extend(settings.gemini_api_keys.split(","))
    seen: set[str] = set()
    keys: list[str] = []
    for item in raw_items:
        cleaned = item.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            keys.append(cleaned)
    return keys
