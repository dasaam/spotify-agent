# FastMCP Server (Python)

Servidor MCP con herramientas de Spotify. La lógica OAuth está concentrada en un solo archivo CLI para ejecución manual.

## Requisitos

- Python 3.10+
- App creada en Spotify Developer Dashboard

## Instalación

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Configuración (`.env`)

```env
SPOTIFY_CLIENT_ID=tu_client_id
SPOTIFY_CLIENT_SECRET=tu_client_secret
SPOTIFY_REDIRECT_URI=http://127.0.0.1:8888/callback
SPOTIFY_SCOPES=user-top-read playlist-read-private playlist-read-collaborative
```

Importante:
- `SPOTIFY_REDIRECT_URI` debe estar registrada exactamente igual en tu app de Spotify.

## Autenticación Spotify (archivo único CLI)

Archivo: `scripts/spotify_auth_cli.py`

Comandos:

```bash
# Flujo recomendado: levanta callback server local temporal y completa OAuth
python scripts/spotify_auth_cli.py local

# Estado actual de tokens
python scripts/spotify_auth_cli.py status

# Renovar access token desde refresh token
python scripts/spotify_auth_cli.py refresh

# Eliminar tokens locales
python scripts/spotify_auth_cli.py logout
```

Opcional (manual):

```bash
python scripts/spotify_auth_cli.py url
python scripts/spotify_auth_cli.py callback --callback-url "http://127.0.0.1:8888/callback?code=...&state=..."
```

## Ejecutar MCP server

```bash
python servers/server.py
```

O con `uv`:

```bash
uv run servers/server.py
```

## Tools MCP disponibles

- `get_top_artists`
- `get_playlists(limit=20, offset=0)`

Ejemplo:
- `get_playlists(limit=10, offset=0)`
- `get_playlists(limit=10, offset=10)`

Nota:
- Los tokens se guardan localmente en `.tokens/spotify.json`.
