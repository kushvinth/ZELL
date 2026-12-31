"""Environment configuration. Every path, origin and limit ZELL reads lives here."""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _int(name: str, default: int) -> int:
    return int(os.getenv(name) or default)


DB_PATH = Path(os.getenv("ZELL_DB_PATH") or "agents.db")
AGENTS_DATA_DIR = Path(os.getenv("ZELL_AGENTS_DATA_DIR") or "agents_data")
OCCUPATIONS_PATH = os.getenv("ZELL_OCCUPATIONS")
CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "").split(",")
    if origin.strip()
]

MAX_POPULATION = _int("ZELL_MAX_POPULATION", 10_000)
MAX_CYCLES = _int("ZELL_MAX_CYCLES", 100)
