"""Tests for playlist tool helpers (ordering plans, payloads, verified writes)."""

from types import SimpleNamespace as NS

import pytest

from music_assistant_mcp.tools import playlists

U = ["u1", "u2", "u3", "u4", "u5"]


def test_plan_insert_appends_by_default_and_past_end():
    assert playlists._plan_insert(U[:2], ["n"], None) == ["u1", "u2", "n"]
    assert playlists._plan_insert(U[:2], ["n"], 9) == ["u1", "u2", "n"]


def test_plan_insert_places_first_new_track_at_position():
    assert playlists._plan_insert(U[:3], ["a", "b"], 1) == ["a", "b", "u1", "u2", "u3"]
    assert playlists._plan_insert(U[:3], ["a", "b"], 3) == ["u1", "u2", "a", "b", "u3"]


def test_plan_move_keeps_relative_order_and_lands_at_to_position():
    # Move tracks 4 and 2 to the top: relative order is by position (2, 4)
    assert playlists._plan_move(U, [4, 2], 1) == ["u2", "u4", "u1", "u3", "u5"]
    # Move track 1 to the end
    assert playlists._plan_move(U, [1], 5) == ["u2", "u3", "u4", "u5", "u1"]
    # Moving to its own position is a no-op
    assert playlists._plan_move(U, [3], 3) == U


def test_first_difference():
    assert playlists._first_difference(U, U) == 5
    assert playlists._first_difference(U, ["u1", "u3"]) == 1
    assert playlists._first_difference(U[:2], U) == 2


def _track(name, uri, position, artist="A"):
    return NS(
        name=name,
        uri=uri,
        position=position,
        artists=[NS(name=artist)],
        album=NS(name="Alb"),
        duration=200,
    )


def _playlist(domain="builtin", editable=True):
    return NS(
        image=NS(path="https://img/x.jpg"),
        name="Mix",
        uri="library://playlist/7",
        item_id=7,
        owner="me",
        is_editable=editable,
        provider_mappings=[NS(provider_domain=domain)],
    )


def test_tracks_payload_has_positions_and_pages():
    tracks = [_track(f"T{i}", f"x://track/{i}", i) for i in range(1, 4)]
    payload = playlists._tracks_payload(_playlist(), tracks, 1, 1)
    assert payload["kind"] == "tracks"
    assert payload["total"] == 3
    assert payload["has_more"] is True
    assert payload["tracks"] == [
        {
            "position": 2,
            "name": "T2",
            "uri": "x://track/2",
            "artist": "A",
            "artists": ["A"],
            "album": "Alb",
            "duration": 200,
        }
    ]
    assert payload["playlist"]["provider"] == "builtin"
    assert payload["playlist"]["item_id"] == "7"
    assert payload["playlist"]["image_url"] == "https://img/x.jpg"
    text = playlists._format_playlist(payload)
    assert "2. T2 — A `x://track/2`" in text
    assert "offset=2" in text


def test_allowed_actions_depend_on_provider_and_editability():
    builtin = playlists.playlist_capabilities(_playlist())
    assert builtin["allowed_actions"] == [
        "add_tracks",
        "remove_tracks",
        "move_tracks",
        "rename",
        "set_image",
        "delete",
    ]
    assert builtin["can_reorder"] is True
    assert builtin["provider"] == "builtin"

    spotify = playlists.playlist_capabilities(_playlist("spotify"))
    assert spotify["allowed_actions"] == ["add_tracks", "remove_tracks"]
    assert spotify["can_reorder"] is False

    followed = playlists.playlist_capabilities(_playlist("spotify", editable=False))
    assert followed["allowed_actions"] == []
    assert followed["is_editable"] is False


def test_list_payload_labels_capabilities():
    payload = playlists._list_payload(
        [_playlist(), _playlist("spotify"), _playlist("spotify", editable=False)],
        0,
        50,
        False,
    )
    assert payload["playlists"][1]["allowed_actions"] == ["add_tracks", "remove_tracks"]
    text = playlists._format_playlist(payload)
    assert "(Music Assistant · editable · reorderable)" in text
    assert "(spotify · editable: append/remove only)" in text
    assert "(spotify · read-only)" in text


def test_search_playlist_results_carry_capabilities():
    from music_assistant_mcp.tools import music

    results = NS(
        artists=[],
        albums=[],
        tracks=[],
        radio=[],
        playlists=[_playlist("spotify")],
    )
    payload = music._search_payload("mix", results, 10)
    brief = payload["playlists"][0]
    assert brief["provider"] == "spotify"
    assert brief["allowed_actions"] == ["add_tracks", "remove_tracks"]
    assert brief["can_reorder"] is False
    assert "(spotify · editable: append/remove only)" in music._format_search(payload)


class FakeMusic:
    """In-memory playlist that can simulate MA's dropped adds."""

    def __init__(self, uris, drop_adds=0):
        self.uris = list(uris)
        self.drop_adds = drop_adds
        self.add_calls = 0

    async def get_playlist_tracks(self, item_id, provider, force_refresh=False):
        return [NS(uri=u) for u in self.uris]

    async def add_playlist_tracks(self, item_id, uris):
        self.add_calls += 1
        if self.drop_adds:
            self.drop_adds -= 1
            return
        self.uris.extend(u for u in uris if u not in self.uris)

    async def remove_playlist_tracks(self, item_id, positions):
        for p in sorted(positions, reverse=True):
            del self.uris[p - 1]


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(playlists, "WRITE_GAP", 0)
    monkeypatch.setattr(playlists, "POLL_INTERVAL", 0)
    monkeypatch.setattr(playlists, "SETTLE_TIMEOUT", 0)


@pytest.mark.asyncio
async def test_rewrite_tail_reorders_from_first_change(fast):
    music = FakeMusic(U)
    target = playlists._plan_move(U, [5], 2)
    result = await playlists._rewrite_tail(music, "7", list(U), target)
    assert result == ["u1", "u5", "u2", "u3", "u4"]


@pytest.mark.asyncio
async def test_append_retries_when_an_add_is_silently_dropped(fast):
    music = FakeMusic(U[:2], drop_adds=2)
    result = await playlists._append_verified(music, "7", ["u3"], 2)
    assert result == ["u1", "u2", "u3"]
    assert music.add_calls == 3


@pytest.mark.asyncio
async def test_rewrite_tail_reports_lost_tracks(fast):
    music = FakeMusic(U[:3], drop_adds=99)
    with pytest.raises(playlists.PlaylistEditError, match="Missing URIs") as exc:
        await playlists._rewrite_tail(music, "7", U[:3], ["u3", "u1", "u2"])
    assert exc.value.fields == {"missing_uris": ["u3", "u1", "u2"]}


@pytest.mark.asyncio
async def test_rewrite_tail_refuses_duplicates(fast):
    music = FakeMusic(["u1", "u2", "u1"])
    with pytest.raises(playlists.PlaylistEditError, match="more than once"):
        await playlists._rewrite_tail(
            music, "7", ["u1", "u2", "u1"], ["u2", "u1", "u1"]
        )
    assert music.uris == ["u1", "u2", "u1"]  # nothing was removed
