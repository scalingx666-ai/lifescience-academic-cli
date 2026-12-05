"""Configuration: environment first, then an optional JSON config file.

Resolution order (highest first):
    CLI flag > environment variable > ~/.config/paper-cli/config.json > default

Secrets are never printed unmasked by ``paper config show``.
"""

from __future__ import annotations

import json
import os
import platform
from dataclasses import dataclass, field
from pathlib import Path

CONFIG_PATH = Path(os.environ.get("PAPER_CLI_CONFIG",
                                  Path.home() / ".config" / "paper-cli" / "config.json"))


def default_cache_dir() -> Path:
    override = os.environ.get("PAPER_CLI_CACHE_DIR")
    if override:
        return Path(override).expanduser()
    if platform.system() == "Darwin":
        return Path.home() / "Library" / "Caches" / "paper-cli"
    if platform.system() == "Windows":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "paper-cli" / "Cache"
    return Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "paper-cli"


@dataclass
class Config:
    email: str = ""
    ncbi_api_key: str = ""
    s2_api_key: str = ""
    openalex_api_key: str = ""
    unpaywall_email: str = ""
    cache_dir: Path = field(default_factory=default_cache_dir)
    cache_enabled: bool = True
    timeout: float = 20.0
    retries: int = 2
    doh: str = "auto"  # auto | on | off
    color: str = "auto"
    config_path: Path = CONFIG_PATH

    @property
    def polite_email(self) -> str:
        return self.unpaywall_email or self.email

    def user_agent(self) -> str:
        from . import __version__

        suffix = f"; mailto:{self.polite_email}" if self.polite_email else ""
        return f"lifescience-academic-cli/{__version__} (+https://github.com/scalingx666-ai/lifescience-academic-cli{suffix})"

    def masked(self) -> dict:
        def mask(value: str) -> str:
            if not value:
                return ""
            if len(value) <= 6:
                return "***"
            return f"{value[:3]}...{value[-2:]}"

        return {
            "email": self.email,
            "unpaywall_email": self.unpaywall_email,
            "ncbi_api_key": mask(self.ncbi_api_key),
            "s2_api_key": mask(self.s2_api_key),
            "openalex_api_key": mask(self.openalex_api_key),
            "cache_dir": str(self.cache_dir),
            "cache_enabled": self.cache_enabled,
            "timeout": self.timeout,
            "retries": self.retries,
            "doh": self.doh,
            "config_path": str(self.config_path),
        }


def _file_values(path: Path) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() not in {"0", "false", "no", "off", ""}


def load_config(*, email: str | None = None, timeout: float | None = None,
                retries: int | None = None, no_cache: bool = False) -> Config:
    fv = _file_values(CONFIG_PATH)

    def pick(env: str, key: str, default: str = "") -> str:
        return os.environ.get(env) or str(fv.get(key) or default)

    cfg = Config(
        email=email if email is not None else pick("PAPER_CLI_EMAIL", "email", pick("NCBI_EMAIL", "email")),
        ncbi_api_key=pick("NCBI_API_KEY", "ncbi_api_key", pick("PAPER_CLI_NCBI_API_KEY", "ncbi_api_key")),
        s2_api_key=pick("SEMANTIC_SCHOLAR_API_KEY", "s2_api_key",
                        pick("PAPER_CLI_S2_API_KEY", "s2_api_key")),
        openalex_api_key=pick("OPENALEX_API_KEY", "openalex_api_key"),
        unpaywall_email=pick("UNPAYWALL_EMAIL", "unpaywall_email"),
        cache_enabled=_env_bool("PAPER_CLI_CACHE", True) and not no_cache,
        doh=(os.environ.get("PAPER_CLI_DOH") or str(fv.get("doh") or "auto")).lower(),
        color=(os.environ.get("PAPER_CLI_COLOR") or str(fv.get("color") or "auto")).lower(),
    )
    raw_timeout = os.environ.get("PAPER_CLI_TIMEOUT")
    if timeout is not None:
        cfg.timeout = timeout
    elif raw_timeout:
        try:
            cfg.timeout = float(raw_timeout)
        except ValueError:
            pass
    raw_retries = os.environ.get("PAPER_CLI_RETRIES")
    if retries is not None:
        cfg.retries = retries
    elif raw_retries:
        try:
            cfg.retries = max(0, int(raw_retries))
        except ValueError:
            pass
    return cfg


TEMPLATE = {
    "email": "you@example.org",
    "ncbi_api_key": "",
    "s2_api_key": "",
    "openalex_api_key": "",
    "unpaywall_email": "you@example.org",
    "doh": "auto",
}


def write_template(path: Path = CONFIG_PATH, *, force: bool = False) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not force:
        raise FileExistsError(str(path))
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(TEMPLATE, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, path)
    return path
