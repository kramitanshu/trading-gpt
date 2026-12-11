"""Project paths and settings, read from environment variables or a local .env file."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def project_root() -> Path:
    return Path(os.environ.get("TGPT_HOME", Path.cwd())).resolve()


def load_env(path: Path | None = None) -> None:
    """Load KEY=VALUE lines from .env into os.environ (existing variables win)."""
    path = path or project_root() / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def data_dir() -> Path:
    return project_root() / "data"


def secrets_dir() -> Path:
    return project_root() / ".secrets"


# Fyers Data API limits (docs, effective 16 Oct 2026), with a safety margin.
# Exceeding the per-minute limit more than 3 times in a day blocks the user for the day,
# so we stay well below it.
PLAN_LIMITS = {
    #            per second, per minute, per day
    "standard": (4, 40, 4500),   # official: 5 / 50 / 5,000
    "prime": (8, 400, 450_000),  # official: 10 / 500 / 5,00,000
}

# How far back intraday history goes on each plan (per Fyers docs).
PLAN_INTRADAY_YEARS = {"standard": 1, "prime": 5}


@dataclass(frozen=True)
class FyersConfig:
    client_id: str
    secret_key: str
    redirect_uri: str
    plan: str = "prime"

    @classmethod
    def from_env(cls) -> "FyersConfig":
        load_env()
        missing = [k for k in ("FYERS_CLIENT_ID", "FYERS_SECRET_KEY", "FYERS_REDIRECT_URI") if not os.environ.get(k)]
        if missing:
            raise SystemExit(
                f"Missing {', '.join(missing)}. Copy .env.example to .env and fill in your Fyers app details."
            )
        plan = os.environ.get("FYERS_PLAN", "prime").lower()
        if plan not in PLAN_LIMITS:
            raise SystemExit(f"FYERS_PLAN must be one of {list(PLAN_LIMITS)}, got {plan!r}")
        return cls(
            client_id=os.environ["FYERS_CLIENT_ID"],
            secret_key=os.environ["FYERS_SECRET_KEY"],
            redirect_uri=os.environ["FYERS_REDIRECT_URI"],
            plan=plan,
        )
