"""Loads config.toml + environment variables into one settings object."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Alternative spellings accepted for some variables.
ENV_ALIASES: dict[str, tuple[str, ...]] = {
    "TAVILY_API_KEY": ("TAVLY_API_KEY",),
    "KEY_AI_API_KEY": ("KIE_API_KEY", "KIE_AI_API_KEY"),
    "AIRTABLE_API_KEY": ("AIRTABLE_TOKEN",),
}


class ConfigError(RuntimeError):
    pass


@dataclass
class Settings:
    raw: dict[str, Any]
    root: Path

    # --- convenience accessors -------------------------------------------
    def section(self, name: str) -> dict[str, Any]:
        return self.raw.get(name, {})

    @property
    def business(self) -> dict[str, Any]:
        return self.section("business")

    @property
    def claude_model(self) -> str:
        return os.getenv("CLAUDE_MODEL") or self.section("claude").get("model", "claude-opus-5-5")

    @property
    def perplexity_model(self) -> str:
        return os.getenv("PERPLEXITY_MODEL") or self.section("web").get("model", "sonar-pro")

    def path(self, relative: str) -> Path:
        p = Path(relative)
        return p if p.is_absolute() else self.root / p

    @property
    def output_dir(self) -> Path:
        return self.path(self.section("report").get("output_dir", "output"))

    @property
    def sqlite_path(self) -> Path:
        return self.path(self.section("storage").get("sqlite_path", "data/content_ideas.sqlite3"))

    # --- secrets ----------------------------------------------------------
    @staticmethod
    def env(name: str) -> str | None:
        for candidate in (name, *ENV_ALIASES.get(name, ())):
            value = os.getenv(candidate, "").strip()
            if value:
                return value
        return None

    def require_env(self, name: str) -> str:
        value = self.env(name)
        if not value:
            raise ConfigError(f"{name} is not set. Add it to .env (see .env.example).")
        return value

    @property
    def airtable_enabled(self) -> bool:
        return bool(self.env("AIRTABLE_API_KEY") and self.env("AIRTABLE_BASE_ID"))

    def table(self, key: str) -> str:
        """Airtable table name for a logical table (trends | ideas | content | analytics)."""
        defaults = {"trends": "Ideas & Trends", "ideas": "Ideas", "content": "Content Queue", "analytics": "Analytics"}
        return self.section("airtable").get(f"{key}_table", defaults[key])

    def airtable(self):
        from .airtable import Airtable
        return Airtable(self.require_env("AIRTABLE_API_KEY"), self.require_env("AIRTABLE_BASE_ID"))

    @property
    def performance_profile_path(self) -> Path:
        return self.path(self.section("feedback").get("profile_path", "data/performance_profile.json"))

    @property
    def manual_posting(self) -> bool:
        """You post from Airtable yourself: [publishing] mode = "manual", or "blotato" with no
        BLOTATO_API_KEY yet (so the machine keeps making ready-to-post packs until Blotato is set up)."""
        if str(self.section("publishing").get("mode", "manual")).lower() != "blotato":
            return True
        return not self.env("BLOTATO_API_KEY")

    @property
    def smtp_enabled(self) -> bool:
        return bool(self.env("SMTP_HOST") and self.env("REPORT_TO") and self.env("REPORT_FROM"))


def load_settings(config_path: str | Path | None = None) -> Settings:
    load_dotenv(PROJECT_ROOT / ".env")
    path = Path(config_path) if config_path else PROJECT_ROOT / "config.toml"
    if not path.exists():
        raise ConfigError(f"Config file not found: {path}")
    with path.open("rb") as fh:
        raw = tomllib.load(fh)
    return Settings(raw=raw, root=PROJECT_ROOT)
