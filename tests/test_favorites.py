"""Tests for the ma_favorite tool against a fake Music Assistant client."""

from types import SimpleNamespace as NS

import pytest
from mcp.server.mcpserver import MCPServer
from music_assistant_models.enums import MediaType
from music_assistant_models.errors import MediaNotFoundError, PlayerCommandFailed

from music_assistant_mcp.tools import favorites


def _item(uri, media_type="playlist", provider="library", favorite=False, name="X"):
    return NS(
        uri=uri,
        name=name,
        media_type=MediaType(media_type),
        provider=provider,
        item_id=uri.rsplit("/", 1)[-1],
        favorite=favorite,
        artists=[],
        provider_mappings=[NS(provider_domain="builtin")],
        is_editable=True,
    )


class FakeMusic:
    def __init__(self, items):
        self.items = {i.uri: i for i in items}
        self.calls = []

    async def get_item_by_uri(self, uri):
        if uri not in self.items:
            raise MediaNotFoundError(f"{uri} not found")
        return self.items[uri]

    async def add_item_to_favorites(self, uri):
        self.calls.append(("add", uri))
        self.items[uri].favorite = True

    async def remove_item_from_favorites(self, media_type, item_id):
        self.calls.append(("remove", media_type, item_id))
        for item in self.items.values():
            if item.item_id == item_id and item.media_type == media_type:
                item.favorite = False

    async def get_library_playlists(self, **kwargs):
        self.calls.append(("list_playlists", kwargs))
        return [i for i in self.items.values() if i.favorite]

    async def get_library_tracks(self, **kwargs):
        self.calls.append(("list_tracks", kwargs))
        return []


class FakePlayers:
    def __init__(self, fail=False):
        self.fail = fail

    async def add_currently_playing_to_favorites(self, player_id):
        if self.fail:
            raise PlayerCommandFailed("No current item to add to favorites")


def _server(music, players=None):
    client = NS(music=music, players=players or FakePlayers())

    async def get_client():
        return client

    mcp = MCPServer("test")
    favorites.register_tools(mcp, get_client)
    return mcp


async def call(mcp, **params) -> dict:
    res = await mcp.call_tool("ma_favorite", {"params": params})
    return getattr(res, "structured_content", None) or res[1]


@pytest.mark.asyncio
async def test_add_and_remove_report_per_uri_outcomes():
    music = FakeMusic([_item("library://playlist/42")])
    mcp = _server(music)

    added = await call(
        mcp, action="add", uris=["library://playlist/42", "spotify://track/nope"]
    )
    assert added["ok"] is False
    assert (added["succeeded"], added["failed"]) == (1, 1)
    ok, missing = added["results"]
    assert ok["ok"] and ok["item"]["favorite"] is True
    assert missing["error_code"] == "not_found"

    removed = await call(mcp, action="remove", uris=["library://playlist/42"])
    assert removed["ok"] is True
    assert removed["results"][0]["item"]["favorite"] is False
    assert ("remove", MediaType.PLAYLIST, "42") in music.calls


@pytest.mark.asyncio
async def test_remove_refuses_items_outside_the_library():
    music = FakeMusic([_item("spotify://track/1", "track", provider="spotify")])
    res = await call(_server(music), action="remove", uris=["spotify://track/1"])
    assert res["results"][0]["error_code"] == "not_in_library"
    assert not any(c[0] == "remove" for c in music.calls)


@pytest.mark.asyncio
async def test_list_filters_types_and_pages():
    music = FakeMusic(
        [_item(f"library://playlist/{i}", favorite=True) for i in range(3)]
    )
    res = await call(_server(music), action="list", media_types=["playlist"], limit=2)
    assert len(res["playlists"]) == 2
    assert res["has_more"] == ["playlist"]
    assert res["playlists"][0]["favorite"] is True
    kwargs = music.calls[0][1]
    assert kwargs["favorite"] is True and kwargs["limit"] == 3
    assert not any(c[0] == "list_tracks" for c in music.calls)


@pytest.mark.asyncio
async def test_missing_parameters_and_nothing_playing_are_structured():
    mcp = _server(FakeMusic([]), FakePlayers(fail=True))
    assert (await call(mcp, action="add"))["error_code"] == "missing_parameter"
    assert (await call(mcp, action="add_now_playing"))[
        "error_code"
    ] == "missing_parameter"
    res = await call(mcp, action="add_now_playing", player_id="kitchen")
    assert res["ok"] is False and res["error_code"] == "nothing_playing"
