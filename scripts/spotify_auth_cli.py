#!/usr/bin/env python3
import argparse
import json
import os
import secrets
import sys
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, urlencode, urlparse

import requests
from dotenv import load_dotenv
from requests.auth import HTTPBasicAuth

load_dotenv(override=True)

AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
DEFAULT_SCOPES = "user-top-read playlist-read-private playlist-read-collaborative"

ROOT = Path(__file__).resolve().parents[1]
TOKENS_DIR = ROOT / ".tokens"
TOKEN_PATH = TOKENS_DIR / "spotify.json"
STATE_PATH = TOKENS_DIR / "spotify_state.json"


class SpotifyAuthError(ValueError):
    pass


def _now() -> int:
    return int(time.time())


def _require_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise SpotifyAuthError(f"Falta configurar {name} en .env")
    return value


def _config() -> dict:
    return {
        "client_id": _require_env("SPOTIFY_CLIENT_ID"),
        "client_secret": _require_env("SPOTIFY_CLIENT_SECRET"),
        "redirect_uri": _require_env("SPOTIFY_REDIRECT_URI"),
        "scopes": os.getenv("SPOTIFY_SCOPES", DEFAULT_SCOPES).strip(),
    }


def _read_json(path: Path) -> Optional[dict]:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def _write_json(path: Path, payload: dict) -> None:
    TOKENS_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def parse_callback_url(callback_url: str) -> dict:
    parsed = urlparse(callback_url)
    query = parse_qs(parsed.query)
    return {
        "code": query.get("code", [None])[0],
        "state": query.get("state", [None])[0],
        "error": query.get("error", [None])[0],
    }


def get_authorize_url() -> str:
    cfg = _config()
    state = secrets.token_urlsafe(24)
    _write_json(STATE_PATH, {"state": state, "created_at": _now()})
    params = {
        "response_type": "code",
        "client_id": cfg["client_id"],
        "scope": cfg["scopes"],
        "redirect_uri": cfg["redirect_uri"],
        "state": state,
        "show_dialog": "true",
    }
    return f"{AUTH_URL}?{urlencode(params)}"


def _save_tokens(token_data: dict) -> dict:
    expires_in = int(token_data.get("expires_in", 3600))
    current = _read_json(TOKEN_PATH) or {}
    payload = {
        "access_token": token_data.get("access_token"),
        "refresh_token": token_data.get("refresh_token") or current.get("refresh_token"),
        "token_type": token_data.get("token_type", "Bearer"),
        "scope": token_data.get("scope") or current.get("scope"),
        "expires_in": expires_in,
        "expires_at": _now() + max(expires_in - 30, 0),
        "updated_at": _now(),
    }

    if not payload["access_token"]:
        raise SpotifyAuthError("Spotify no devolvió access_token")
    if not payload["refresh_token"]:
        raise SpotifyAuthError("No hay refresh_token; repite la autenticación")

    _write_json(TOKEN_PATH, payload)
    return payload


def _raise_spotify_error(response: requests.Response) -> None:
    detail = response.text
    try:
        detail = json.dumps(response.json())
    except Exception:
        pass
    raise SpotifyAuthError(f"Error Spotify auth ({response.status_code}): {detail}")


def exchange_code_for_token(code: str, state: Optional[str] = None) -> dict:
    if not code:
        raise SpotifyAuthError("Debes proporcionar el parámetro code")

    cfg = _config()
    saved_state = _read_json(STATE_PATH)
    expected_state = saved_state.get("state") if saved_state else None

    if expected_state and state != expected_state:
        raise SpotifyAuthError("State inválido en callback de Spotify")

    response = requests.post(
        TOKEN_URL,
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": cfg["redirect_uri"],
        },
        auth=HTTPBasicAuth(cfg["client_id"], cfg["client_secret"]),
        timeout=20,
    )

    if response.status_code != 200:
        _raise_spotify_error(response)

    token_payload = _save_tokens(response.json())
    return {
        "ok": True,
        "expires_at": token_payload["expires_at"],
        "scope": token_payload.get("scope"),
    }


def refresh_access_token(refresh_token: Optional[str] = None) -> dict:
    cfg = _config()
    current = _read_json(TOKEN_PATH) or {}
    token = refresh_token or current.get("refresh_token")
    if not token:
        raise SpotifyAuthError("No hay refresh_token guardado; autentica de nuevo")

    response = requests.post(
        TOKEN_URL,
        data={"grant_type": "refresh_token", "refresh_token": token},
        auth=HTTPBasicAuth(cfg["client_id"], cfg["client_secret"]),
        timeout=20,
    )

    if response.status_code != 200:
        _raise_spotify_error(response)

    token_payload = _save_tokens(response.json())
    return token_payload


def get_valid_access_token() -> str:
    current = _read_json(TOKEN_PATH) or {}
    access_token = current.get("access_token")
    expires_at = int(current.get("expires_at", 0))

    if access_token and _now() < expires_at:
        return access_token

    refreshed = refresh_access_token(current.get("refresh_token"))
    return refreshed["access_token"]


def get_auth_status() -> dict:
    current = _read_json(TOKEN_PATH) or {}
    expires_at = int(current.get("expires_at", 0))
    has_token = bool(current.get("access_token"))
    has_refresh = bool(current.get("refresh_token"))
    return {
        "authenticated": has_token and (_now() < expires_at or has_refresh),
        "has_access_token": has_token,
        "has_refresh_token": has_refresh,
        "expires_at": expires_at,
        "expires_in_seconds": max(expires_at - _now(), 0),
        "scope": current.get("scope"),
    }


def clear_tokens() -> None:
    for path in (TOKEN_PATH, STATE_PATH):
        if path.exists():
            path.unlink()


def run_local_callback_flow(timeout_seconds: int = 180, auto_open: bool = True) -> dict:
    cfg = _config()
    parsed = urlparse(cfg["redirect_uri"])
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port
    expected_path = parsed.path or "/"

    if not port:
        raise SpotifyAuthError("SPOTIFY_REDIRECT_URI debe incluir puerto, por ejemplo :8888")

    callback_data: dict = {}

    class SpotifyCallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            req = urlparse(self.path)
            if req.path != expected_path:
                self.send_response(404)
                self.end_headers()
                return

            query = parse_qs(req.query)
            callback_data["code"] = query.get("code", [None])[0]
            callback_data["state"] = query.get("state", [None])[0]
            callback_data["error"] = query.get("error", [None])[0]

            html = (
                "<html><body><h2>Spotify auth recibida.</h2>"
                "<p>Ya puedes volver al cliente MCP.</p></body></html>"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html.encode("utf-8"))))
            self.end_headers()
            self.wfile.write(html.encode("utf-8"))

        def log_message(self, format: str, *args) -> None:  # noqa: A003
            return

    authorize_url = get_authorize_url()

    try:
        httpd = HTTPServer((host, port), SpotifyCallbackHandler)
    except OSError as exc:
        raise SpotifyAuthError(
            f"No se pudo iniciar callback server en {host}:{port}: {exc}"
        ) from exc

    httpd.timeout = max(int(timeout_seconds), 1)

    if auto_open:
        webbrowser.open(authorize_url)

    started_at = _now()
    try:
        while _now() - started_at < timeout_seconds:
            httpd.handle_request()
            if callback_data:
                if callback_data.get("error"):
                    raise SpotifyAuthError(
                        f"Spotify devolvió error={callback_data['error']}"
                    )
                code = callback_data.get("code")
                state = callback_data.get("state")
                if not code:
                    raise SpotifyAuthError("Callback recibido sin code")
                result = exchange_code_for_token(code=code, state=state)
                return {
                    "ok": True,
                    "method": "local_callback_server",
                    "expires_at": result.get("expires_at"),
                    "scope": result.get("scope"),
                }
    finally:
        httpd.server_close()

    return {
        "ok": False,
        "error": f"Timeout esperando callback en {host}:{port}{expected_path}",
        "authorize_url": authorize_url,
    }


def _print(payload: dict) -> None:
    print(json.dumps(payload, indent=2, ensure_ascii=False))


def cmd_local(args: argparse.Namespace) -> int:
    try:
        result = run_local_callback_flow(
            timeout_seconds=args.timeout,
            auto_open=not args.no_open,
        )
        _print(result)
        return 0 if result.get("ok") else 1
    except SpotifyAuthError as exc:
        _print({"ok": False, "error": str(exc)})
        return 1


def cmd_url(_: argparse.Namespace) -> int:
    try:
        _print({"ok": True, "authorize_url": get_authorize_url()})
        return 0
    except SpotifyAuthError as exc:
        _print({"ok": False, "error": str(exc)})
        return 1


def cmd_callback(args: argparse.Namespace) -> int:
    try:
        code = args.code or ""
        state = args.state or ""
        if args.callback_url:
            parsed = parse_callback_url(args.callback_url)
            if parsed.get("error"):
                _print({"ok": False, "error": f"Spotify devolvió error={parsed['error']}"})
                return 1
            code = parsed.get("code") or code
            state = parsed.get("state") or state

        if not code:
            _print({"ok": False, "error": "No se encontró code"})
            return 1

        _print(exchange_code_for_token(code=code, state=state or None))
        return 0
    except SpotifyAuthError as exc:
        _print({"ok": False, "error": str(exc)})
        return 1


def cmd_status(_: argparse.Namespace) -> int:
    _print(get_auth_status())
    return 0


def cmd_logout(_: argparse.Namespace) -> int:
    clear_tokens()
    _print({"ok": True, "message": "Tokens eliminados"})
    return 0


def cmd_refresh(_: argparse.Namespace) -> int:
    try:
        token_payload = refresh_access_token()
        _print({
            "ok": True,
            "expires_at": token_payload.get("expires_at"),
            "scope": token_payload.get("scope"),
        })
        return 0
    except SpotifyAuthError as exc:
        _print({"ok": False, "error": str(exc)})
        return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="CLI de autenticación Spotify")
    sub = parser.add_subparsers(dest="command", required=True)

    p_local = sub.add_parser("local", help="Flujo automático con callback server local")
    p_local.add_argument("--timeout", type=int, default=180, help="Timeout en segundos")
    p_local.add_argument("--no-open", action="store_true", help="No abrir navegador automáticamente")
    p_local.set_defaults(func=cmd_local)

    p_url = sub.add_parser("url", help="Genera authorize_url")
    p_url.set_defaults(func=cmd_url)

    p_callback = sub.add_parser("callback", help="Intercambia code por tokens")
    p_callback.add_argument("--callback-url", default="", help="URL completa de callback")
    p_callback.add_argument("--code", default="", help="Code OAuth")
    p_callback.add_argument("--state", default="", help="State OAuth")
    p_callback.set_defaults(func=cmd_callback)

    p_status = sub.add_parser("status", help="Estado de autenticación")
    p_status.set_defaults(func=cmd_status)

    p_refresh = sub.add_parser("refresh", help="Renovar access token con refresh token")
    p_refresh.set_defaults(func=cmd_refresh)

    p_logout = sub.add_parser("logout", help="Eliminar tokens locales")
    p_logout.set_defaults(func=cmd_logout)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
