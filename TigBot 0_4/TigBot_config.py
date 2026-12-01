"""Original: Blk-S-Bellamy; 2.0 configuration changes: ChaseTigerJ fork.

SPDX-License-Identifier: GPL-3.0-only
No file writes or credential validation occurs on import.
"""
from dataclasses import dataclass, field
import os
from pathlib import Path
from typing import Mapping

REPOSITORY = Path(__file__).resolve().parents[1]


class ConfigurationError(ValueError):
    """Safe configuration error; never includes supplied values."""


def _bool(env, name):
    value = env.get(name, "false").strip().lower()
    if value not in {"true", "false"}:
        raise ConfigurationError(f"{name} must be true or false.")
    return value == "true"


def _ids(env, name):
    try:
        values = tuple(dict.fromkeys(int(x.strip()) for x in env.get(name, "").split(",") if x.strip()))
        if any(value <= 0 or value >= 2**63 for value in values):
            raise ValueError
        return values
    except ValueError:
        raise ConfigurationError(f"{name} must contain positive Discord IDs.") from None


def _id(env, name):
    raw = env.get(name, "0").strip()
    values = _ids({name: "" if raw == "0" else raw}, name)
    if len(values) > 1:
        raise ConfigurationError(f"{name} accepts one Discord ID.")
    return values[0] if values else 0


def external_path(value, name):
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise ConfigurationError(f"{name} must be an absolute path outside the checkout.")
    path = path.resolve()
    if path == REPOSITORY or REPOSITORY in path.parents:
        raise ConfigurationError(f"{name} must be outside the checkout.")
    return path


@dataclass(frozen=True)
class Settings:
    discord_token: str = field(default="", repr=False)
    guild_ids: tuple[int, ...] = ()
    data_dir: Path = field(default_factory=lambda: Path.home() / ".local/share/tigbot")
    moderation_enabled: bool = False
    vc_creation_id: int = 0
    vc_category_id: int = 0
    voice_cleanup_on_startup: bool = False
    joke_database: Path | None = None
    ai_enabled: bool = False
    message_content: bool = False
    ai_channel_ids: tuple[int, ...] = ()
    openai_api_key: str = field(default="", repr=False)
    openai_model: str = "gpt-4.1-mini"

    def validate(self, *, require_token=False):
        external_path(str(self.data_dir), "TIGBOT_DATA_DIR")
        if self.joke_database:
            external_path(str(self.joke_database), "TIGBOT_JOKE_DATABASE")
        if require_token and not self.discord_token:
            raise ConfigurationError("DISCORD_TOKEN is required.")
        if require_token and not self.guild_ids:
            raise ConfigurationError("TIGBOT_GUILD_IDS must allow at least one test server.")
        if bool(self.vc_creation_id) != bool(self.vc_category_id):
            raise ConfigurationError("Voice creation needs both channel and category IDs.")
        if self.ai_enabled and not (self.openai_api_key and self.openai_model.strip() and self.message_content and self.ai_channel_ids):
            raise ConfigurationError("AI requires OPENAI_API_KEY, OPENAI_MODEL, TIGBOT_MESSAGE_CONTENT=true and TIGBOT_AI_CHANNEL_IDS.")


def load_settings(env: Mapping[str, str] | None = None):
    env = os.environ if env is None else env
    settings = Settings(
        discord_token=env.get("DISCORD_TOKEN", "").strip(),
        guild_ids=_ids(env, "TIGBOT_GUILD_IDS"),
        data_dir=external_path(env.get("TIGBOT_DATA_DIR", str(Path.home() / ".local/share/tigbot")), "TIGBOT_DATA_DIR"),
        moderation_enabled=_bool(env, "TIGBOT_MODERATION_ENABLED"),
        vc_creation_id=_id(env, "TIGBOT_VC_CREATION_ID"),
        vc_category_id=_id(env, "TIGBOT_VC_CATEGORY_ID"),
        voice_cleanup_on_startup=_bool(env, "TIGBOT_VOICE_CLEANUP_ON_STARTUP"),
        joke_database=external_path(env["TIGBOT_JOKE_DATABASE"], "TIGBOT_JOKE_DATABASE") if env.get("TIGBOT_JOKE_DATABASE") else None,
        ai_enabled=_bool(env, "TIGBOT_AI_ENABLED"),
        message_content=_bool(env, "TIGBOT_MESSAGE_CONTENT"),
        ai_channel_ids=_ids(env, "TIGBOT_AI_CHANNEL_IDS"),
        openai_api_key=env.get("OPENAI_API_KEY", "").strip(),
        openai_model=env.get("OPENAI_MODEL", "gpt-4.1-mini").strip(),
    )
    settings.validate()
    return settings
