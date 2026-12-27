import json
from pathlib import Path

import pytest

from backend.config import Settings


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def config(tmp_path):
    values = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
    values["cache"]["disk_path"] = tmp_path / "data" / "cache.json"
    values["cache"]["usage_disk_path"] = tmp_path / "data" / "usage-cache.json"
    values["providers"]["gemini"]["usage_manual_path"] = tmp_path / "data" / "gemini-usage.json"
    values["providers"]["gemini"]["usage_local_conversations_dir"] = None
    values["providers"]["claude"]["usage_archive_path"] = tmp_path / "data" / "claude-usage.json"
    return Settings.model_validate(values)
