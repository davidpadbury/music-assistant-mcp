"""Integration tests for playlist tools.

Works on a throwaway Music Assistant (builtin) playlist that is deleted
afterwards. Nothing is played.
"""

import pytest
from mcp.server.mcpserver import MCPServer
from music_assistant_client import MusicAssistantClient
from music_assistant_models.enums import MediaType

from music_assistant_mcp.tools import playlists

PLAYLIST_NAME = "zz ma-mcp integration test"


@pytest.fixture
def mcp(client: MusicAssistantClient) -> MCPServer:
    async def get_client() -> MusicAssistantClient:
        return client

    server = MCPServer("test")
    playlists.register_tools(server, get_client)
    return server


async def call(mcp: MCPServer, tool: str, **params) -> dict:
    res = await mcp.call_tool(tool, {"params": params})
    return getattr(res, "structured_content", None) or res[1]


@pytest.fixture
async def track_uris(client: MusicAssistantClient) -> list[str]:
    results = await client.music.search("love", [MediaType.TRACK], limit=10)
    uris = list(dict.fromkeys(t.uri for t in results.tracks if t.uri))[:4]
    if len(uris) < 4:
        pytest.skip("Need at least 4 tracks in search results")
    return uris


async def test_playlist_lifecycle_preserves_order(mcp: MCPServer, track_uris):
    created = await call(mcp, "ma_edit_playlist", action="create", name=PLAYLIST_NAME)
    assert created["ok"], created
    uri = created["playlist"]["uri"]
    assert created["playlist"]["can_reorder"] is True
    assert "move_tracks" in created["playlist"]["allowed_actions"]
    try:

        async def current() -> list[str]:
            tracks = (await call(mcp, "ma_playlist", playlist=uri))["tracks"]
            assert [t["position"] for t in tracks] == list(range(1, len(tracks) + 1))
            return [t["uri"] for t in tracks]

        added = await call(
            mcp,
            "ma_edit_playlist",
            action="add_tracks",
            playlist=uri,
            uris=track_uris[:3],
        )
        assert added["ok"] and added["added"] == 3, added
        before = await current()

        inserted = await call(
            mcp,
            "ma_edit_playlist",
            action="add_tracks",
            playlist=uri,
            uris=track_uris[3:],
            position=1,
        )
        assert inserted["ok"] and inserted["added"] == 1, inserted
        after_insert = await current()
        assert after_insert[1:] == before

        moved = await call(
            mcp,
            "ma_edit_playlist",
            action="move_tracks",
            playlist=uri,
            positions=[1],
            to_position=4,
        )
        assert moved["ok"], moved
        assert await current() == [*after_insert[1:], after_insert[0]]

        removed = await call(
            mcp, "ma_edit_playlist", action="remove_tracks", playlist=uri, positions=[2]
        )
        assert removed["ok"] and removed["total_tracks"] == 3, removed

        bad = await call(
            mcp,
            "ma_edit_playlist",
            action="remove_tracks",
            playlist=uri,
            positions=[99],
        )
        assert bad["ok"] is False

        image = "https://example.com/cover.jpg"
        set_img = await call(
            mcp, "ma_edit_playlist", action="set_image", playlist=uri, image_url=image
        )
        assert set_img["ok"] and set_img["playlist"]["image_url"] == image, set_img
        listed = await call(mcp, "ma_playlist", playlist=uri)
        assert listed["playlist"]["image_url"] == image
        cleared = await call(
            mcp, "ma_edit_playlist", action="set_image", playlist=uri, image_url=""
        )
        assert cleared["ok"] and cleared["playlist"]["image_url"] is None, cleared

        renamed = await call(
            mcp,
            "ma_edit_playlist",
            action="rename",
            playlist=uri,
            name=PLAYLIST_NAME + "!",
        )
        assert renamed["ok"] and renamed["playlist"]["name"] == PLAYLIST_NAME + "!"
    finally:
        deleted = await call(mcp, "ma_edit_playlist", action="delete", playlist=uri)
        assert deleted["ok"], deleted


async def test_list_editable_playlists(mcp: MCPServer):
    listed = await call(mcp, "ma_playlist", editable_only=True, limit=5)
    assert listed["kind"] == "list"
    assert all(p["is_editable"] for p in listed["playlists"])


async def test_reorder_refused_on_provider_playlist(mcp: MCPServer):
    """Non-Music-Assistant playlists refuse reordering before any write."""
    listed = await call(mcp, "ma_playlist", editable_only=True, limit=200)
    others = [p for p in listed["playlists"] if not p["can_reorder"]]
    if not others:
        pytest.skip("No editable playlist on a streaming provider")
    target = others[0]
    assert target["allowed_actions"] == ["add_tracks", "remove_tracks"]

    refused = await call(
        mcp,
        "ma_edit_playlist",
        action="move_tracks",
        playlist=target["uri"],
        positions=[1],
        to_position=2,
    )
    assert refused["ok"] is False
    assert refused["error_code"] == "unsupported_for_provider"
    assert refused["playlist"]["allowed_actions"] == target["allowed_actions"]
