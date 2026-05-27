#!/usr/bin/env python3
import argparse
import json
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.spotify_auth_cli import SpotifyAuthError, get_valid_access_token  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Depura respuesta de Spotify /me/playlists sin MCP"
    )
    parser.add_argument("--limit", type=int, default=5, help="1..50")
    parser.add_argument("--offset", type=int, default=0, help=">=0")
    parser.add_argument(
        "--summary",
        action="store_true",
        help="Muestra resumen de playlists en lugar del JSON completo",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()

    if args.limit < 1 or args.limit > 50:
        print(json.dumps({"ok": False, "error": "limit debe estar entre 1 y 50"}, indent=2))
        return 1
    if args.offset < 0:
        print(json.dumps({"ok": False, "error": "offset debe ser >= 0"}, indent=2))
        return 1

    try:
        token = get_valid_access_token()
    except SpotifyAuthError as exc:
        print(json.dumps({"ok": False, "error": f"auth: {exc}"}, indent=2, ensure_ascii=False))
        return 1

    try:
        response = requests.get(
            "https://api.spotify.com/v1/me/playlists",
            headers={"Authorization": f"Bearer {token}"},
            params={"limit": args.limit, "offset": args.offset},
            timeout=20,
        )
        payload = response.json()
    except requests.RequestException as exc:
        print(json.dumps({"ok": False, "error": f"http: {exc}"}, indent=2, ensure_ascii=False))
        return 1
    except ValueError:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "Respuesta no JSON",
                    "status": response.status_code,
                    "text": response.text[:500],
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 1

    print(f"status: {response.status_code}")

    if response.status_code >= 400:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 1

    if args.summary:
        items = payload.get("items", [])
        summary = {
            "ok": True,
            "total": payload.get("total"),
            "limit": payload.get("limit"),
            "offset": payload.get("offset"),
            "returned": len(items),
            "items": [
                {
                    "name": item.get("name"),
                    "id": item.get("id"),
                    "tracks_total": (item.get("tracks") or {}).get("total"),
                    "owner": (item.get("owner") or {}).get("display_name"),
                }
                for item in items
            ],
        }
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return 0

    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
