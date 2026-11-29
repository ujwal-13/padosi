"""Voice settings: padosi-ai/voice/.env (keys, gitignored), then the process env. LLM settings stay in agent/.env."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import dotenv_values

VOICE_DIR = Path(__file__).resolve().parents[3] / "voice"
_FILE = {k: v for k, v in dotenv_values(VOICE_DIR / ".env").items() if v} if (VOICE_DIR / ".env").exists() else {}


def voice_env(name: str, default: str = "") -> str:
    return os.getenv(name) or _FILE.get(name) or default


def reload() -> None:
    global _FILE
    _FILE = {k: v for k, v in dotenv_values(VOICE_DIR / ".env").items() if v} if (VOICE_DIR / ".env").exists() else {}
