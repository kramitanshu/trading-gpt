"""Fyers login: get a login URL, exchange the auth code for a token, cache it for the day.

Fyers access tokens are valid for one trading day, so log in once each morning.
"""
from __future__ import annotations

import json
import secrets as pysecrets
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

from tgpt.config import FyersConfig, project_root, secrets_dir

IST = ZoneInfo("Asia/Kolkata")
TOKEN_FILE = "fyers_token.json"


def _session(cfg: FyersConfig, state: str | None = None):
    from fyers_apiv3 import fyersModel

    return fyersModel.SessionModel(
        client_id=cfg.client_id,
        secret_key=cfg.secret_key,
        redirect_uri=cfg.redirect_uri,
        response_type="code",
        grant_type="authorization_code",
        state=state,
    )


def login_url(cfg: FyersConfig) -> tuple[str, str]:
    state = pysecrets.token_urlsafe(16)
    return _session(cfg, state).generate_authcode(), state


def extract_auth_code(text: str, expected_state: str | None = None) -> str:
    """Accept either the full redirected URL or just the auth code."""
    text = text.strip()
    if "auth_code=" not in text:
        return text
    params = parse_qs(urlparse(text).query)
    if expected_state and params.get("state", [None])[0] not in (expected_state, None):
        raise ValueError("State in the redirect URL does not match. Start the login again.")
    return params["auth_code"][0]


def exchange_code(cfg: FyersConfig, auth_code: str) -> str:
    session = _session(cfg)
    session.set_token(auth_code)
    resp = session.generate_token()
    token = resp.get("access_token") if isinstance(resp, dict) else None
    if not token:
        raise RuntimeError(f"Fyers did not return an access token: {resp}")
    save_token(token)
    return token


def _token_path() -> Path:
    return secrets_dir() / TOKEN_FILE


def save_token(token: str) -> None:
    path = _token_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"access_token": token, "date": datetime.now(IST).date().isoformat()}))
    try:
        path.chmod(0o600)
    except OSError:
        pass


def load_token() -> str | None:
    """Return today's cached token, or None if missing or from a previous day."""
    path = _token_path()
    if not path.exists():
        return None
    data = json.loads(path.read_text())
    if data.get("date") != datetime.now(IST).date().isoformat():
        return None
    return data.get("access_token")


def get_client(cfg: FyersConfig):
    from fyers_apiv3 import fyersModel

    token = load_token()
    if not token:
        raise SystemExit("No valid Fyers token for today. Run:  python -m tgpt fyers-login")
    log_dir = project_root() / "logs"
    log_dir.mkdir(exist_ok=True)
    return fyersModel.FyersModel(client_id=cfg.client_id, token=token, is_async=False, log_path=str(log_dir))
