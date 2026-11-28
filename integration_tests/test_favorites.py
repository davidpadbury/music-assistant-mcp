"""Integration tests for ma_favorite.

Favorites a throwaway Music Assistant playlist, then deletes it.
Nothing is played.
"""

import pytest
from mcp.server.mcpserver import MCPServer
from music_assistant_client import MusicAssistantClient

from music_assistant_mcp.tools import favorites, playlists

PLAYLIST_NAME = "zz ma-mcp favorite test"


@pytest.fixture
def mcp(client: MusicAssistantClient) -> MCPServer:
    async def get_client() -> MusicAssistantClient:
        return client

    server = MCPServer("test")
    playlists.register_tools(server, get_client)
    favorites.register_tools(server, get_client)
    return server


async def call(mcp: MCPServer, tool: str, **params) -> dict:
    res = await mcp.call_tool(tool, {"params": params})
    return getattr(res, "structured_content", None) or res[1]


async def test_favorite_playlist_round_trip(mcp: MCPServer):
    created = await call(mcp, "ma_edit_playlist", action="create", name=PLAYLIST_NAME)
    assert created["ok"], created
    uri = created["playlist"]["uri"]
    try:
        assert created["playlist"]["favorite"] in (False, None)

        added = await call(mcp, "ma_favorite", action="add", uris=[uri])
        assert added["ok"], added
        assert added["results"][0]["item"]["favorite"] is True

        listed = await call(
            mcp,
            "ma_favorite",
            action="list",
            media_types=["playlist"],
            search=PLAYLIST_NAME,
        )
        assert uri in [p["uri"] for p in listed["playlists"]]
        assert listed["tracks"] == []

        only = await call(mcp, "ma_playlist", favorites_only=True, search=PLAYLIST_NAME)
        assert [p["uri"] for p in only["playlists"]] == [uri]
        assert only["playlists"][0]["favorite"] is True

        removed = await call(mcp, "ma_favorite", action="remove", uris=[uri])
        assert removed["ok"], removed
        assert removed["results"][0]["item"]["favorite"] is False

        only = await call(mcp, "ma_playlist", favorites_only=True, search=PLAYLIST_NAME)
        assert only["playlists"] == []
    finally:
        deleted = await call(mcp, "ma_edit_playlist", action="delete", playlist=uri)
        assert deleted["ok"], deleted


async def test_unknown_uri_is_a_structured_failure(mcp: MCPServer):
    res = await call(
        mcp, "ma_favorite", action="add", uris=["library://playlist/999999999"]
    )
    assert res["ok"] is False
    assert res["results"][0]["error_code"] == "not_found"
