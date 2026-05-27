import sys
import json
import re
import unicodedata
from pathlib import Path
from urllib.parse import urlencode

import requests
from dotenv import load_dotenv
from fastmcp import FastMCP
from typing import Annotated
from bs4 import BeautifulSoup
import logging

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.spotify_auth_cli import SpotifyAuthError, get_valid_access_token

load_dotenv(override=True)

mcp = FastMCP("spotimcp")

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(message)s")
logger = logging.getLogger("spotiMCP")

def _spotify_get(path: str, params: dict | None = None) -> dict:
    token = get_valid_access_token()
    response = requests.get(
        f"https://api.spotify.com/v1/{path}",
        headers={"Authorization": f"Bearer {token}"},
        params=params,
        timeout=20,
    )
    response.raise_for_status()
    return response.json()

def _spotify_post(path: str, payload: dict | None = None, params: dict | None = None) -> dict:
    token = get_valid_access_token()
    response = requests.post(
        f"https://api.spotify.com/v1/{path}",
        headers={"Authorization": f"Bearer {token}"},
        params=params,
        json=payload,
        timeout=20,
    )
    response.raise_for_status()
    return response.json()

def _beatport_search_first_track(query: str, locale: str = "es") -> dict:
    search_url = f"https://www.beatport.com/{locale}/search"
    response = requests.get(
        search_url,
        params={"q": query},
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=20,
    )
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")
    next_data_script = soup.find("script", id="__NEXT_DATA__", type="application/json")
    if not next_data_script or not next_data_script.string:
        raise ValueError("No se encontró __NEXT_DATA__ en respuesta de Beatport")

    payload = json.loads(next_data_script.string)
    queries = (
        payload.get("props", {})
        .get("pageProps", {})
        .get("dehydratedState", {})
        .get("queries", [])
    )

    tracks: list[dict] = []
    for query_data in queries:
        state_data = (query_data.get("state") or {}).get("data") or {}
        tracks = (state_data.get("tracks") or {}).get("data") or []
        if tracks:
            break

    if not tracks:
        return {
            "ok": True,
            "query": query,
            "search_url": f"{search_url}?{urlencode({'q': query})}",
            "found": False,
            "result": None,
        }

    first_track = tracks[0]
    artist_names = [
        artist.get("artist_name")
        for artist in first_track.get("artists", [])
        if isinstance(artist, dict) and artist.get("artist_name")
    ]
    genre_value = first_track.get("genre")
    if isinstance(genre_value, list):
        first_genre = genre_value[0] if genre_value else {}
        genre_name = first_genre.get("genre_name") if isinstance(first_genre, dict) else None
    elif isinstance(genre_value, dict):
        genre_name = genre_value.get("genre_name")
    else:
        genre_name = None

    return {
        "ok": True,
        "query": query,
        "search_url": f"{search_url}?{urlencode({'q': query})}",
        "found": True,
        "result": {
            "track_name": first_track.get("track_name"),
            "artists": artist_names,
            "genre": genre_name
        },
    }


def _normalize_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    without_marks = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    return without_marks.strip().casefold()

@mcp.tool()
def get_playlists(
    limit: Annotated[int, "Número de playlists a devolver (1-50)"] = 50,
    offset: Annotated[int, "Desplazamiento para la paginación"] = 0
) -> dict:
    logger.error(f"Herramienta get_playlists accedida")

    try:
        if limit < 1 or limit > 50:
            raise ValueError("limit debe estar entre 1 y 50")
        if offset < 0:
            raise ValueError("offset debe ser >= 0")
        payload = _spotify_get("me/playlists", params={"limit": limit, "offset": offset})
        playlists = [
            {"id": playlist.get("id"), "name": playlist.get("name")}
            for playlist in payload.get("items", [])
        ]
        return {
            "ok": True,
            "total": payload.get("total"),
            "limit": payload.get("limit"),
            "offset": payload.get("offset"),
            "next": payload.get("next"),
            "previous": payload.get("previous"),
            "items": playlists,
        }
    except (SpotifyAuthError, ValueError, requests.RequestException) as exc:
        logger.error(f"Error get_playlists: {str(exc)}")
        return {"ok": False, "error": str(exc)}


@mcp.tool()
def get_playlists_total() -> dict:
    logger.error("Herramienta get_playlists_total accedida")

    try:
        payload = _spotify_get("me/playlists", params={"limit": 1, "offset": 0})
        return {"ok": True, "total": payload.get("total", 0)}
    except (SpotifyAuthError, requests.RequestException) as exc:
        logger.error(f"Error get_playlists_total: {str(exc)}")
        return {"ok": False, "error": str(exc)}


@mcp.tool()
def find_playlist_by_name(
    playlist_name: Annotated[str, "Nombre de la playlist a buscar"] = "",
    contains: Annotated[bool, "Si True, permite coincidencia parcial"] = False,
    max_pages: Annotated[int, "Máximo de páginas de 50 playlists a revisar"] = 100,
) -> dict:
    logger.error("Herramienta find_playlist_by_name accedida")

    try:
        playlist_name = playlist_name.strip()
        if not playlist_name:
            raise ValueError("playlist_name es requerido")
        if max_pages < 1:
            raise ValueError("max_pages debe ser >= 1")

        target = _normalize_text(playlist_name)
        limit = 50
        offset = 0
        checked = 0
        total = None

        for page in range(1, max_pages + 1):
            payload = _spotify_get("me/playlists", params={"limit": limit, "offset": offset})
            total = payload.get("total")
            items = payload.get("items", [])
            checked += len(items)

            for playlist in items:
                raw_name = playlist.get("name") or ""
                candidate = _normalize_text(raw_name)
                matched = target in candidate if contains else target == candidate
                if matched:
                    return {
                        "ok": True,
                        "found": True,
                        "playlist": {
                            "id": playlist.get("id"),
                            "name": playlist.get("name"),
                        },
                        "page": page,
                        "offset": offset,
                        "checked": checked,
                        "total": total,
                    }

            if not payload.get("next"):
                break
            offset += limit

        return {
            "ok": True,
            "found": False,
            "playlist": None,
            "checked": checked,
            "total": total,
            "searched_name": playlist_name,
        }
    except (SpotifyAuthError, ValueError, requests.RequestException) as exc:
        logger.error(f"Error find_playlist_by_name: {str(exc)}")
        return {"ok": False, "error": str(exc)}
    
@mcp.tool()
def get_playlists_items(
    playlist_id: Annotated[str, "Id de la playlist"] = "",
    limit: Annotated[int, "Número de items a devolver (1-50)"] = 20,
    offset: Annotated[int, "Desplazamiento para la paginación"] = 0
) -> dict:
    logger.error(f"Herramienta get_playlists_items accedida")

    try:
        playlist_id = playlist_id.strip()
        if not playlist_id:
            raise ValueError("playlist_id es requerido")
        if limit < 1 or limit > 50:
            raise ValueError("limit debe estar entre 1 y 50")
        if offset < 0:
            raise ValueError("offset debe ser >= 0")
        payload = _spotify_get(f"playlists/{playlist_id}/items", params={"limit": limit, "offset": offset})
        items = []
        for playlist_item in payload.get("items", []):
            item = playlist_item.get("item") or {}
            artist_names = [
                artist.get("name")
                for artist in item.get("artists", [])
                if isinstance(artist, dict) and artist.get("name")
            ]
            items.append({"id":item.get("id"), "name": item.get("name"), "artists": artist_names})
    
        return {
            "ok": True,
            "total": payload.get("total"),
            "limit": payload.get("limit"),
            "offset": payload.get("offset"),
            "next": payload.get("next"),
            "previous": payload.get("previous"),
            "items": items,
        }
    except (SpotifyAuthError, ValueError, requests.RequestException) as exc:
        logger.error(f"Error get_playlists_items: {str(exc)}")
        return {"ok": False, "error": str(exc)}

@mcp.tool()
def create_playlist(
    name: Annotated[str, "Nombre de la nueva playlist"] = "",
    description: Annotated[str, "Descripción de la playlist"] = "",
    public: Annotated[bool, "Visibilidad pública de la playlist"] = True,
) -> dict:
    logger.error("Herramienta create_playlist accedida")

    try:
        name = name.strip()
        description = description.strip()
        if not name:
            raise ValueError("name es requerido")

        payload = _spotify_post(
            "me/playlists",
            payload={
                "name": name,
                "description": description,
                "public": public,
            },
        )

        return {
            "ok": True,
            "id": payload.get("id"),
            "name": payload.get("name"),
            "description": payload.get("description"),
            "public": payload.get("public"),
        }
    except (SpotifyAuthError, ValueError, requests.RequestException) as exc:
        logger.error(f"Error create_playlist: {str(exc)}")
        return {"ok": False, "error": str(exc)}

@mcp.tool()
def add_playlist_items(
    playlist_id: Annotated[str, "Id de la playlist"] = "",
    track_ids_csv: Annotated[str, "IDs de tracks separados por comas, sin espacios"] = "",
    position: Annotated[int, "Posición donde insertar (>= 0)"] = 0,
) -> dict:
    logger.error("Herramienta add_playlist_items accedida")

    try:
        playlist_id = playlist_id.strip()
        track_ids_csv = track_ids_csv.strip()

        if not playlist_id:
            raise ValueError("playlist_id es requerido")
        if not track_ids_csv:
            raise ValueError("Debes enviar track_ids_csv")
        if position < 0:
            raise ValueError("position debe ser >= 0")

        uris: list[str] = []
        track_ids = [track_id.strip() for track_id in track_ids_csv.split(",") if track_id.strip()]
        if not track_ids:
            raise ValueError("No se encontraron track IDs válidos en track_ids_csv")
        if any(" " in track_id for track_id in track_ids):
            raise ValueError("Cada track ID debe estar sin espacios")
        if any(not re.fullmatch(r"[A-Za-z0-9]{22}", track_id) for track_id in track_ids):
            raise ValueError("Cada track ID debe ser alfanumérico de 22 caracteres")
        uris = [f"spotify:track:{track_id}" for track_id in track_ids]

        payload = _spotify_post(
            f"playlists/{playlist_id}/items",
            params={"uris": ",".join(uris)},
            payload={
                "uris": uris,
                "position": position,
            },
        )

        return {
            "ok": True,
            "playlist_id": playlist_id,
            "snapshot_id": payload.get("snapshot_id"),
            "uris": uris,
        }
    except (SpotifyAuthError, ValueError, requests.RequestException) as exc:
        logger.error(f"Error add_playlist_items: {str(exc)}")
        return {"ok": False, "error": str(exc)}


@mcp.tool()
def search_beatport_track(
    track_name: Annotated[str, "Nombre de la canción"] = "",
    artists: Annotated[str, "Artistas separados por coma"] = "",
    locale: Annotated[str, "Idioma de Beatport (es, en, fr, de)"] = "es",
) -> dict:
    logger.error(f"Herramienta search_beatport_track accedida")

    try:
        track_name = track_name.strip()
        artists = artists.strip()
        if not track_name:
            raise ValueError("track_name es requerido")

        query = " ".join(part for part in [track_name, artists] if part)
        return _beatport_search_first_track(query=query, locale=locale)
    except (ValueError, requests.RequestException) as exc:
        logger.error(f"Error search_beatport_track: {str(exc)}")
        return {"ok": False, "error": str(exc)}

"""
@mcp.tool()
def search_beatport_first_playlist_item(
    playlist_id: Annotated[str, "Id de la playlist"] = "",
    locale: Annotated[str, "Idioma de Beatport (es, en, fr, de)"] = "es",
) -> dict:
    try:
        playlist_response = get_playlists_items(playlist_id=playlist_id, limit=1, offset=0)
        if not playlist_response.get("ok"):
            return playlist_response

        items = playlist_response.get("items") or []
        if not items:
            return {"ok": False, "error": "La playlist no tiene items"}

        first_item = items[0]
        name = (first_item.get("name") or "").strip()
        artists = first_item.get("artists") or []
        artists_csv = ", ".join(a for a in artists if isinstance(a, str) and a.strip())
        query = " ".join(part for part in [name, artists_csv] if part).strip()
        if not query:
            return {"ok": False, "error": "No se pudo construir query del primer item"}

        beatport = _beatport_search_first_track(query=query, locale=locale)
        beatport["source_item"] = first_item
        return beatport
    except (ValueError, requests.RequestException) as exc:
        return {"ok": False, "error": str(exc)}
"""

if __name__ == "__main__":
    mcp.run()
