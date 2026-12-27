import json
import os
import re
from datetime import date
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator


class ConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


def public_text(value: str, maximum: int = 160) -> str:
    # These are operator-supplied public labels. Raw upstream strings never use
    # this path as a way to become public.
    if not value.strip() or len(value) > maximum or not value.isprintable():
        raise ValueError("Invalid public label")
    if re.search(
        r"[@/\\]|[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}\b|"
        r"\b(?:\d{1,3}\.){3}\d{1,3}\b|\b[\da-f:]+::[\da-f:]*\b|"
        r"\b(?:bearer|token|uid|account[ _-]?id|traceback)\b|"
        r"[A-Za-z0-9_-]{20,}|\d{6,}",
        value,
        re.IGNORECASE | re.ASCII,
    ):
        raise ValueError("Public label contains a private value")
    return value


class NamedProvider(ConfigModel):
    name: str

    @field_validator("name")
    @classmethod
    def valid_name(cls, value: str) -> str:
        return public_text(value)


class WindowedConfig(NamedProvider):
    plan_name: str | None = None
    renewal_date: date | None = None
    renewal_cycle: Literal["once", "monthly"] = "once"

    @field_validator("plan_name")
    @classmethod
    def valid_plan(cls, value: str | None) -> str | None:
        return public_text(value) if value is not None else None

    @field_validator("renewal_date", mode="before")
    @classmethod
    def valid_date(cls, value: object) -> object:
        if value is not None and (not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value)):
            raise ValueError("Use YYYY-MM-DD for renewal_date")
        return value


class GeminiConfig(WindowedConfig):
    snapshot_source: Literal["swr_cli", "manual_local", "disabled"] = "swr_cli"
    manual_snapshot_path: Path = Path("data/gemini-snapshot.json")
    usage_manual_path: Path = Path("data/gemini-usage.json")
    usage_local_conversations_dir: Path | None = None


class ClaudeConfig(NamedProvider):
    error_title: str
    error_description: str
    usage_archive_path: Path = Path("data/claude-usage.json")

    @field_validator("error_title", "error_description")
    @classmethod
    def valid_message(cls, value: str, info) -> str:
        return public_text(value, 280 if info.field_name == "error_description" else 160)


class WorkBuddyConfig(NamedProvider):
    base_reset_fallback: Literal["calendar_month", "none", "disabled"] | None = None
    cycle_timezone: str

    @field_validator("cycle_timezone")
    @classmethod
    def valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Expected an IANA time zone") from None
        return value


class Providers(ConfigModel):
    chatgpt: WindowedConfig
    gemini: GeminiConfig
    claude: ClaudeConfig
    workbuddy: WorkBuddyConfig


ProviderTTL = Annotated[int, Field(strict=True, ge=60, le=86400)]
DailyUsageTTL = Annotated[int, Field(strict=True, ge=86400, le=604800)]


class TTLs(ConfigModel):
    chatgpt: ProviderTTL = 900
    gemini: ProviderTTL = 1800
    workbuddy: ProviderTTL = 900
    workbuddy_usage: Annotated[int, Field(strict=True, ge=300, le=604800)] = 1800


class UsageTTLs(ConfigModel):
    chatgpt: DailyUsageTTL = 86400
    workbuddy: DailyUsageTTL = 86400


class CacheConfig(ConfigModel):
    disk_path: Path = Path("data/cache.json")
    usage_disk_path: Path = Path("data/usage-cache.json")
    ttls: TTLs = Field(default_factory=TTLs)
    usage_ttls: UsageTTLs = Field(default_factory=UsageTTLs)


class Settings(ConfigModel):
    listen_host: str = "0.0.0.0"
    listen_port: Annotated[int, Field(strict=True, ge=1, le=65535)] = 18765
    cors_origins: list[str] = Field(default_factory=list)
    cache: CacheConfig = Field(default_factory=CacheConfig)
    providers: Providers

    @field_validator("cors_origins")
    @classmethod
    def exact_origins(cls, values: list[str]) -> list[str]:
        for value in values:
            origin = urlsplit(value)
            if (
                origin.scheme not in {"http", "https"} or not origin.hostname
                or origin.username is not None or origin.path or origin.query
                or origin.fragment or "*" in value or not value.isascii()
                or any(ord(char) <= 32 or ord(char) == 127 for char in value)
            ):
                raise ValueError("Use explicit HTTP(S) origins")
            # Accessing port also validates its syntax and range.
            _ = origin.port
        return values


class ConfigError(Exception):
    pass


def load_settings() -> Settings:
    path = Path(os.environ.get("AI_QUOTA_CONFIG", "./config.json"))
    try:
        contents = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise ConfigError("Config file missing. Copy config.example.json to config.json or set AI_QUOTA_CONFIG.") from None
    except (OSError, UnicodeError):
        raise ConfigError("Config file could not be read as UTF-8.") from None
    try:
        return Settings.model_validate(json.loads(contents))
    except ValidationError as error:
        # Unknown field names and invalid values can contain private input.
        if any(issue["loc"] == ("providers", "workbuddy", "cycle_timezone") for issue in error.errors()):
            raise ConfigError("Invalid providers.workbuddy.cycle_timezone. Use an IANA time zone.") from None
        raise ConfigError("Invalid configuration. Check config.example.json.") from None
    except ValueError:
        raise ConfigError("Config file contains invalid JSON.") from None
