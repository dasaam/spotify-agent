import asyncio
import logging
import os
import shlex
from datetime import datetime

from agent_framework import Agent, MCPStdioTool
from agent_framework.openai import OpenAIChatClient
from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv
from pydantic import BaseModel
from rich import print
from rich.logging import RichHandler

# Configure logging
logging.basicConfig(level=logging.WARNING, format="%(message)s", datefmt="[%X]", handlers=[RichHandler()])
logger = logging.getLogger("agentframework_mcp_http")
logger.setLevel(logging.INFO)

load_dotenv(override=True)

MCP_SERVER_COMMAND = os.getenv("MCP_SERVER_COMMAND", "python3")
MCP_SERVER_ARGS = shlex.split(os.getenv("MCP_SERVER_ARGS", "servers/server.py"))

# Configure chat client based on API_HOST
API_HOST = os.getenv("API_HOST", "openai")

if API_HOST == "azure":
    client = OpenAIChatClient(
        model=os.environ.get("AZURE_OPENAI_CHAT_DEPLOYMENT"),
        credential=DefaultAzureCredential(),
        azure_endpoint=os.environ.get("AZURE_OPENAI_ENDPOINT"),
        api_version=os.environ.get("AZURE_OPENAI_VERSION"),
    )
elif API_HOST == "github":
    client = OpenAIChatClient(
        base_url="https://models.github.ai/inference",
        api_key=os.environ["GITHUB_TOKEN"],
        model=os.getenv("GITHUB_MODEL", "openai/gpt-4o"),
    )
elif API_HOST == "ollama":
    client = OpenAIChatClient(
        base_url=os.environ.get("OLLAMA_ENDPOINT", "http://localhost:11434/v1"),
        api_key="none",
        model=os.environ.get("OLLAMA_MODEL", "llama3.1:latest"),
    )
else:
    client = OpenAIChatClient(
        api_key=os.environ.get("OPENAI_API_KEY"), model=os.environ.get("OPENAI_MODEL", "gpt-4o")
    )


class PlaylistItem(BaseModel):
    id: str | None = None
    name: str | None = None


class PlaylistsOutput(BaseModel):
    total: int | None = None
    limit: int | None = None
    offset: int | None = None
    items: list[PlaylistItem] = []


# --- Main Agent Logic ---
async def mcp_example() -> None:
    async with (
        MCPStdioTool(name="Spotify MCP Server", command=MCP_SERVER_COMMAND, args=MCP_SERVER_ARGS) as mcp_server,
        Agent(
            client=client,
            name="Agente para spotify",
            instructions=f"Eres un agente de spotify y responde usando las herramientas disponibles. Responde solo con los datos solicitados, sin explicaciones adicionales.",
            tools=[mcp_server]
        ) as agent,
    ):
        #SE QUEDO EN **Hold It Down (DARE)** - Melodic House & Techno Y el siguiente offset es 2032
        user_query = "Dame las canciones de mi playlist con id 60UNAYIKMJIDHrWAOtyeb0 solo dame 5 resultados, manda parametro de offset 2313 y dame el genero de los tracks despues verifica cada cancion y busca en mis playlist si existe una llamada igual (case insensitive) que el genero de la cancion. Si no esta crea la playlist y ahi mete la cancion, en caso de que si esta la playlist agrega los tracks a la lista existente que le corresponda genero con nombre de playlist"
        #user_query = "Dame el id y nombre de una lista que se llama trance"
        result = await agent.run(user_query)
        if result.value is not None:
            print(result.value.model_dump())
        else:
            print(result.text)


if __name__ == "__main__":
    asyncio.run(mcp_example())
