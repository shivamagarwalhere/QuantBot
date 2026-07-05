"""Optional local dashboard basic auth."""

from __future__ import annotations

import base64
import secrets

from fastapi import Request
from fastapi.responses import PlainTextResponse, Response

from trade_commander.config import AppConfig


def dashboard_auth_required(config: AppConfig) -> bool:
    """Return whether dashboard auth is configured."""

    return bool(config.dashboard_auth_username and config.dashboard_auth_password)


def authorize_dashboard_request(request: Request, config: AppConfig) -> Response | None:
    """Return an auth challenge response when the request is not allowed."""

    if not dashboard_auth_required(config):
        return None

    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "basic" or not value:
        return _unauthorized_response()

    try:
        decoded = base64.b64decode(value).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return _unauthorized_response()

    username, separator, password = decoded.partition(":")
    if not separator:
        return _unauthorized_response()

    expected_username = config.dashboard_auth_username or ""
    expected_password = config.dashboard_auth_password or ""
    username_ok = secrets.compare_digest(username, expected_username)
    password_ok = secrets.compare_digest(password, expected_password)
    if username_ok and password_ok:
        return None
    return _unauthorized_response()


def _unauthorized_response() -> Response:
    return PlainTextResponse(
        "Unauthorized",
        status_code=401,
        headers={"WWW-Authenticate": 'Basic realm="trade_commander"'},
    )
