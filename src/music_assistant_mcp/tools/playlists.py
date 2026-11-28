"""Playlist tools for Music Assistant MCP server.

Music Assistant has native playlists (the "builtin" provider) and can also
edit playlists owned on streaming providers such as Spotify or Subsonic.
All edits target the library record (library://playlist/<id>).
"""

import asyncio
import re
import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent
from music_assistant_client import MusicAssistantClient
from music_assistant_models.enums import ImageType, MediaType
from music_assistant_models.media_items import MediaItemImage
from music_assistant_models.unique_list import UniqueList
from pydantic import BaseModel, Field

from ..client import tool_errors, with_reconnect
from .result import action_result, error_result
from .schemas import PlaylistPayload

_LIBRARY_PLAYLIST_URI = re.compile(r"^library://playlist/(?P<item_id>\d+)$")

BUILTIN_DOMAIN = "builtin"


def _provider_domains(playlist) -> list[str]:
    """Provider domains backing a playlist (e.g. ['spotify'], ['builtin'])."""
    domains = []
    for mapping in getattr(playlist, "provider_mappings", None) or []:
        domain = getattr(mapping, "provider_domain", None)
        if domain and domain not in domains:
            domains.append(domain)
    return domains


def _is_builtin(playlist) -> bool:
    return BUILTIN_DOMAIN in _provider_domains(playlist)


# Edits that persist on any editable playlist vs. only on Music Assistant's
# own (builtin) playlists: on streaming providers a rename/delete would only
# touch the local library record, and the remove-then-re-add rewrite used for
# ordering is not safe against their caches.
APPEND_REMOVE_ACTIONS = ["add_tracks", "remove_tracks"]
BUILTIN_ONLY_ACTIONS = ["move_tracks", "rename", "set_image", "delete"]

PROVIDER_LABELS = {BUILTIN_DOMAIN: "Music Assistant"}


def playlist_allowed_actions(playlist) -> list[str]:
    """ma_edit_playlist actions this playlist supports (empty if read-only)."""
    if not getattr(playlist, "is_editable", False):
        return []
    if _is_builtin(playlist):
        return [*APPEND_REMOVE_ACTIONS, *BUILTIN_ONLY_ACTIONS]
    return list(APPEND_REMOVE_ACTIONS)


def playlist_capabilities(playlist) -> dict[str, Any]:
    """Structured capability fields shared by ma_playlist and ma_search."""
    domains = _provider_domains(playlist)
    allowed = playlist_allowed_actions(playlist)
    return {
        "provider": domains[0] if domains else None,
        "is_editable": bool(getattr(playlist, "is_editable", False)),
        "allowed_actions": allowed,
        "can_reorder": "move_tracks" in allowed,
    }


def _provider_label(domain: str | None) -> str:
    return PROVIDER_LABELS.get(domain or "", domain or "unknown")


def _capability_label(p: dict[str, Any]) -> str:
    """Human summary of what can be done, e.g. 'editable: append/remove only'."""
    if not p["is_editable"]:
        return "read-only"
    if p["can_reorder"]:
        return "editable · reorderable"
    return "editable: append/remove only"


def _image_url(playlist) -> str | None:
    image = getattr(playlist, "image", None)
    return getattr(image, "path", None) or None


def playlist_label(p: dict[str, Any]) -> str:
    """'Music Assistant · editable · reorderable' style summary of a brief."""
    return f"{_provider_label(p.get('provider'))} · {_capability_label(p)}"


def _playlist_brief(playlist) -> dict[str, Any]:
    """Machine-readable playlist fields."""
    return {
        "name": getattr(playlist, "name", None),
        "uri": getattr(playlist, "uri", None),
        "item_id": str(getattr(playlist, "item_id", "")),
        "owner": getattr(playlist, "owner", None) or None,
        "image_url": _image_url(playlist),
        "favorite": getattr(playlist, "favorite", None),
        **playlist_capabilities(playlist),
    }


def _track_brief(track, fallback_position: int) -> dict[str, Any]:
    """Machine-readable playlist track, keyed by its 1-based position."""
    artists = [
        a.name
        for a in getattr(track, "artists", None) or []
        if getattr(a, "name", None)
    ]
    album = getattr(track, "album", None)
    return {
        "position": getattr(track, "position", None) or fallback_position,
        "name": getattr(track, "name", None),
        "uri": getattr(track, "uri", None),
        "artist": artists[0] if artists else None,
        "artists": artists,
        "album": getattr(album, "name", None) if album is not None else None,
        "duration": getattr(track, "duration", None),
    }


def _tracks_payload(playlist, tracks, offset: int, limit: int) -> dict[str, Any]:
    briefs = [_track_brief(t, i + 1) for i, t in enumerate(tracks)]
    page = briefs[offset : offset + limit]
    return {
        "kind": "tracks",
        "playlist": _playlist_brief(playlist),
        "total": len(briefs),
        "offset": offset,
        "limit": limit,
        "has_more": offset + len(page) < len(briefs),
        "playlists": [],
        "tracks": page,
    }


def _list_payload(playlists, offset: int, limit: int, has_more: bool) -> dict[str, Any]:
    return {
        "kind": "list",
        "playlist": None,
        "total": None,
        "offset": offset,
        "limit": limit,
        "has_more": has_more,
        "playlists": [_playlist_brief(p) for p in playlists],
        "tracks": [],
    }


def _format_playlist(payload: dict[str, Any]) -> str:
    """Render the playlist payload as human-readable text."""
    if payload["kind"] == "list":
        lines = ["# Playlists\n"]
        if not payload["playlists"]:
            lines.append("No playlists found.")
        for p in payload["playlists"]:
            star = "★ " if p.get("favorite") else ""
            lines.append(f"- {star}{p['name']} `{p['uri']}` ({playlist_label(p)})")
        if payload["has_more"]:
            next_offset = payload["offset"] + len(payload["playlists"])
            lines.append(f"\n**More playlists available.** Use `offset={next_offset}`.")
        lines.append(
            "\n*Pass a playlist URI to ma_playlist to see its tracks, "
            "or to ma_edit_playlist to change it.*"
        )
        return "\n".join(lines)

    p = payload["playlist"]
    lines = [
        f"# {p['name']}",
        f"`{p['uri']}` · {playlist_label(p)} · {payload['total']} tracks\n",
    ]
    for t in payload["tracks"]:
        by = f" — {t['artist']}" if t["artist"] else ""
        lines.append(f"{t['position']}. {t['name']}{by} `{t['uri']}`")
    if payload["has_more"]:
        next_offset = payload["offset"] + len(payload["tracks"])
        lines.append(f"\n**More tracks available.** Use `offset={next_offset}`.")
    lines.append(
        "\n*Positions are 1-based; use them with "
        "ma_edit_playlist(action='remove_tracks').*"
    )
    return "\n".join(lines)


async def _resolve_library_playlist(client: MusicAssistantClient, uri: str):
    """Resolve a playlist URI to its library record, or raise ValueError."""
    match = _LIBRARY_PLAYLIST_URI.match(uri)
    if match:
        return await client.music.get_playlist(match["item_id"], "library")
    item = await client.music.get_item_by_uri(uri)
    if getattr(item, "media_type", None) != MediaType.PLAYLIST:
        raise ValueError(f"{uri} is not a playlist")
    if getattr(item, "provider", None) != "library":
        raise ValueError(
            f"{uri} is not in the Music Assistant library. Use the library:// "
            "URI shown by ma_playlist (only library playlists can be edited)."
        )
    return item


class PlaylistEditError(Exception):
    """A playlist write did not land as requested."""

    def __init__(self, message: str, **fields: Any):
        super().__init__(message)
        self.fields = fields


def _plan_insert(
    current: Sequence[str], new_uris: Sequence[str], position: int | None
) -> list[str]:
    """Target track order after inserting new_uris at a 1-based position."""
    if position is None or position > len(current):
        return [*current, *new_uris]
    index = position - 1
    return [*current[:index], *new_uris, *current[index:]]


def _plan_move(
    current: Sequence[str], positions: Sequence[int], to_position: int
) -> list[str]:
    """Target order after moving tracks (kept in their relative order).

    The moved block is taken out, then reinserted so its first track lands
    at the 1-based `to_position` of the final playlist.
    """
    picked = sorted(set(positions))
    moving = [current[p - 1] for p in picked]
    rest = [uri for i, uri in enumerate(current, start=1) if i not in set(picked)]
    index = to_position - 1
    return [*rest[:index], *moving, *rest[index:]]


def _first_difference(current: Sequence[str], target: Sequence[str]) -> int:
    """0-based index of the first position where current and target differ."""
    for i, (a, b) in enumerate(zip(current, target, strict=False)):
        if a != b:
            return i
    return min(len(current), len(target))


# Music Assistant applies playlist edits in background tasks and skips any
# added track it believes is already in the playlist. The builtin provider
# caches a playlist's tracks keyed on the file's mtime in whole seconds, so a
# removal written in the same second as the previous write leaves that cache
# stale and a following re-add of the removed tracks is silently dropped.
# Waiting past a second boundary before every removal avoids that; adds are
# idempotent, so re-sending one that landed nothing is a safe fallback.
WRITE_GAP = 1.1
POLL_INTERVAL = 0.3
SETTLE_TIMEOUT = 3.0
MAX_ADD_ATTEMPTS = 5


async def _playlist_uris(music, item_id: str) -> list[str]:
    tracks = await music.get_playlist_tracks(item_id, "library", force_refresh=True)
    return [getattr(t, "uri", None) or "" for t in tracks]


async def _wait_for_count(
    music, item_id: str, done: Callable[[int], bool]
) -> list[str]:
    """Poll the playlist until done(track_count) or the settle timeout."""
    deadline = time.monotonic() + SETTLE_TIMEOUT
    while True:
        uris = await _playlist_uris(music, item_id)
        if done(len(uris)) or time.monotonic() >= deadline:
            return uris
        await asyncio.sleep(POLL_INTERVAL)


async def _remove_verified(
    music, item_id: str, positions: Sequence[int], before: int
) -> list[str]:
    """Remove 1-based positions and wait until the playlist shrinks."""
    expected = before - len(set(positions))
    await asyncio.sleep(WRITE_GAP)
    await music.remove_playlist_tracks(item_id, tuple(sorted(set(positions))))
    uris = await _wait_for_count(music, item_id, lambda n: n <= expected)
    if len(uris) != expected:
        raise PlaylistEditError(
            f"Removal did not complete: expected {expected} tracks, found {len(uris)}"
        )
    return uris


async def _append_verified(
    music, item_id: str, uris: Sequence[str], before: int
) -> list[str]:
    """Append uris in order, re-sending while a stale duplicate check drops all.

    Stops once anything lands: a partial result means the provider rejected
    some tracks (unavailable there, or already in the playlist).
    """
    expected = before + len(uris)
    current: list[str] = []
    for _ in range(MAX_ADD_ATTEMPTS):
        await music.add_playlist_tracks(item_id, list(uris))
        current = await _wait_for_count(music, item_id, lambda n: n >= expected)
        if len(current) > before:
            return current
        await asyncio.sleep(WRITE_GAP)
    return current


async def _rewrite_tail(
    music, item_id: str, current: list[str], target: list[str]
) -> list[str]:
    """Make the playlist match target by rewriting it from the first change.

    Music Assistant can only append and remove, so tracks from the first
    differing position onward are removed and re-appended in target order.
    """
    start = _first_difference(current, target)
    tail = target[start:]
    if len(set(tail)) != len(tail) or set(tail) & set(target[:start]):
        raise PlaylistEditError(
            "This change would re-add a track that appears more than once, and "
            "Music Assistant drops duplicates. Remove the duplicate first."
        )
    if start < len(current):
        current = await _remove_verified(
            music, item_id, range(start + 1, len(current) + 1), len(current)
        )
    if not tail:
        return current
    result = await _append_verified(music, item_id, tail, len(current))
    if result[:start] != target[:start] or len(result) <= start:
        raise PlaylistEditError(
            f"Re-adding tracks after position {start} failed; the playlist "
            f"now has {len(result)} tracks. Missing URIs, in order: "
            f"{[u for u in tail if u not in result]}",
            missing_uris=[u for u in tail if u not in result],
        )
    return result


def register_tools(
    mcp: MCPServer, get_client: Callable[[], Awaitable[MusicAssistantClient]]
):
    """Register playlist tools with the MCP server."""

    class PlaylistInput(BaseModel):
        """Input for listing playlists or reading one playlist's tracks."""

        playlist: str | None = Field(
            default=None,
            description=(
                "Playlist URI (e.g. 'library://playlist/97'). Omit to list "
                "library playlists instead."
            ),
        )
        search: str | None = Field(
            default=None,
            description="When listing, only return playlists whose name matches",
        )
        editable_only: bool = Field(
            default=False,
            description="When listing, only return playlists you can edit",
        )
        favorites_only: bool = Field(
            default=False,
            description="When listing, only return favorite playlists",
        )
        limit: int = Field(
            default=50, ge=1, le=200, description="Maximum items to return (1-200)"
        )
        offset: int = Field(default=0, ge=0, description="Items to skip for paging")

    @mcp.tool()
    @with_reconnect
    @tool_errors
    async def ma_playlist(
        params: PlaylistInput,
    ) -> Annotated[CallToolResult, PlaylistPayload]:
        """List library playlists, or show one playlist's tracks.

        - No `playlist`: lists playlists (use `editable_only=true` to find
          ones you can add to, `favorites_only=true` for favorites).
        - With `playlist`: returns its tracks with 1-based positions, which
          ma_edit_playlist uses for removal.

        Play a playlist with ma_play_media using its URI.
        """
        client = await get_client()

        if params.playlist:
            playlist = await _resolve_library_playlist(client, params.playlist)
            tracks = await client.music.get_playlist_tracks(
                str(playlist.item_id), "library", force_refresh=True
            )
            payload = _tracks_payload(playlist, tracks, params.offset, params.limit)
        elif params.editable_only:
            # Editability is not a server-side filter: fetch all, filter here
            everything = await client.music.get_library_playlists(
                favorite=params.favorites_only or None,
                search=params.search,
                order_by="sort_name",
            )
            editable = [p for p in everything if getattr(p, "is_editable", False)]
            page = editable[params.offset : params.offset + params.limit]
            payload = _list_payload(
                page,
                params.offset,
                params.limit,
                params.offset + len(page) < len(editable),
            )
        else:
            fetched = await client.music.get_library_playlists(
                favorite=params.favorites_only or None,
                search=params.search,
                limit=params.limit + 1,
                offset=params.offset,
                order_by="sort_name",
            )
            payload = _list_payload(
                fetched[: params.limit],
                params.offset,
                params.limit,
                len(fetched) > params.limit,
            )

        return CallToolResult(
            content=[TextContent(type="text", text=_format_playlist(payload))],
            structured_content=payload,
        )

    class EditPlaylistInput(BaseModel):
        """Input for creating or modifying a playlist."""

        action: Literal[
            "create",
            "add_tracks",
            "remove_tracks",
            "move_tracks",
            "rename",
            "set_image",
            "delete",
        ] = Field(
            description=(
                "'create' = new playlist (needs name), "
                "'add_tracks' = add tracks in the given order (needs playlist, "
                "uris; optional position to insert instead of append), "
                "'remove_tracks' = remove by position (needs playlist, positions), "
                "'move_tracks' = reorder (needs playlist, positions, to_position; "
                "Music Assistant playlists only), "
                "'rename' = change name (needs playlist, name; Music Assistant "
                "playlists only), "
                "'set_image' = set or clear the cover image (needs playlist, "
                "image_url; Music Assistant playlists only), "
                "'delete' = permanently delete (needs playlist; Music Assistant "
                "playlists only)"
            )
        )
        playlist: str | None = Field(
            default=None,
            description="Library playlist URI from ma_playlist, e.g. 'library://playlist/97'",
        )
        name: str | None = Field(
            default=None, min_length=1, description="Playlist name (create/rename)"
        )
        provider: str | None = Field(
            default=None,
            description=(
                "For create: where to create it, as a provider domain or instance "
                "id (e.g. 'spotify'). Omit for a Music Assistant playlist, which "
                "can hold tracks from any provider and supports every action. "
                "Playlists on other providers only allow add_tracks (append) and "
                "remove_tracks, so omit this if you will need to insert, "
                "reorder, rename or delete."
            ),
        )
        uris: list[str] | None = Field(
            default=None,
            min_length=1,
            description=(
                "Track URIs to add, in playlist order (from ma_search or "
                "ma_browse). Album URIs add the whole album in track order."
            ),
        )
        position: int | None = Field(
            default=None,
            ge=1,
            description=(
                "For add_tracks: 1-based position the first new track should "
                "occupy (Music Assistant playlists only). Omit to append."
            ),
        )
        positions: list[int] | None = Field(
            default=None,
            min_length=1,
            description=(
                "1-based track positions (from ma_playlist) to remove or move. "
                "Moved tracks keep their relative order."
            ),
        )
        to_position: int | None = Field(
            default=None,
            ge=1,
            description=(
                "For move_tracks: 1-based position the first moved track should "
                "occupy in the resulting playlist (1 = top)."
            ),
        )
        image_url: str | None = Field(
            default=None,
            description=(
                "For set_image: http(s) URL of the cover image (it is linked, not "
                "uploaded, so it must stay reachable), e.g. an album's image_url. "
                "Pass an empty string to clear the image."
            ),
        )

    @mcp.tool()
    @with_reconnect
    @tool_errors
    async def ma_edit_playlist(params: EditPlaylistInput) -> CallToolResult:
        """Create, edit, reorder, rename, set the image of, or delete a playlist.

        Track order is preserved: uris are added in the order given.

        Typical flow: ma_search for tracks → ma_edit_playlist(action='create',
        name=...) → ma_edit_playlist(action='add_tracks', playlist=<uri>,
        uris=[...]). Call ma_playlist first to see current positions before
        removing or moving tracks; positions shift after every edit.

        Each playlist from ma_playlist/ma_search carries `allowed_actions` and
        `can_reorder`; check them before editing. Music Assistant playlists
        allow everything; other providers' playlists allow only add_tracks
        (append, no position) and remove_tracks. When order matters, create a
        Music Assistant playlist (omit provider). Inserting or
        moving rewrites the playlist from the first changed position onward,
        so edits near the top of a long playlist take a little longer.
        """
        client = await get_client()
        music = client.music

        if params.action == "create":
            if not params.name:
                return error_result(
                    "'create' requires name", error_code="missing_parameter"
                )
            created = await music.create_playlist(params.name, params.provider)
            brief = _playlist_brief(created)
            return action_result(
                f"Created playlist '{brief['name']}' `{brief['uri']}` "
                f"({brief['provider']})",
                action="create",
                playlist=brief,
            )

        if not params.playlist:
            return error_result(
                f"'{params.action}' requires playlist", error_code="missing_parameter"
            )
        playlist = await _resolve_library_playlist(client, params.playlist)
        brief = _playlist_brief(playlist)
        item_id = brief["item_id"]

        if not brief["is_editable"]:
            return error_result(
                f"Playlist '{brief['name']}' is read-only (not owned by you or "
                "generated by the provider). Create a new playlist instead.",
                error_code="read_only",
                playlist=brief,
            )

        if params.action not in brief["allowed_actions"] or (
            params.action == "add_tracks"
            and params.position is not None
            and not brief["can_reorder"]
        ):
            what = (
                "Inserting at a position"
                if params.action == "add_tracks"
                else f"'{params.action}'"
            )
            return error_result(
                f"{what} is only supported for Music Assistant playlists; "
                f"'{brief['name']}' lives on {brief['provider']}, which allows "
                f"{brief['allowed_actions']} (add_tracks without position). "
                "Do it in that service, or create a Music Assistant playlist.",
                error_code="unsupported_for_provider",
                playlist=brief,
            )

        if params.action in ("add_tracks", "remove_tracks", "move_tracks"):
            try:
                return await _edit_tracks(music, params, brief)
            except PlaylistEditError as exc:
                return error_result(
                    f"Playlist '{brief['name']}': {exc}",
                    error_code="edit_failed",
                    playlist=brief,
                    **exc.fields,
                )

        if params.action == "rename":
            if not params.name:
                return error_result(
                    "'rename' requires name", error_code="missing_parameter"
                )
            old_name = brief["name"]
            playlist.name = params.name
            updated = await music.update_playlist(item_id, playlist, overwrite=True)
            new_brief = _playlist_brief(updated)
            return action_result(
                f"Renamed '{old_name}' to '{new_brief['name']}'",
                action="rename",
                playlist=new_brief,
            )

        if params.action == "set_image":
            if params.image_url is None:
                return error_result(
                    "'set_image' requires image_url (empty string clears it)",
                    error_code="missing_parameter",
                )
            url = params.image_url.strip()
            if url and not url.startswith(("http://", "https://")):
                return error_result(
                    f"image_url must be an http(s) URL, got {url!r}",
                    error_code="invalid_image_url",
                )
            playlist.metadata.images = UniqueList(
                [
                    MediaItemImage(
                        type=ImageType.THUMB,
                        path=url,
                        provider=BUILTIN_DOMAIN,
                        remotely_accessible=True,
                    )
                ]
                if url
                else []
            )
            updated = await music.update_playlist(item_id, playlist, overwrite=True)
            new_brief = _playlist_brief(updated)
            if new_brief["image_url"] != (url or None):
                return error_result(
                    f"Image update did not apply to '{brief['name']}'",
                    error_code="edit_failed",
                    playlist=new_brief,
                )
            return action_result(
                f"{'Set' if url else 'Cleared'} image for '{brief['name']}'",
                action="set_image",
                playlist=new_brief,
            )

        if params.action == "delete":
            await music.remove_item_from_library(MediaType.PLAYLIST, item_id)
            return action_result(
                f"Deleted playlist '{brief['name']}'",
                action="delete",
                playlist=brief,
            )

        return error_result(
            f"Unknown action: {params.action}", error_code="unknown_action"
        )

    async def _edit_tracks(music, params, brief: dict[str, Any]) -> CallToolResult:
        """Apply add/remove/move, verifying the playlist afterwards."""
        item_id = brief["item_id"]
        name = brief["name"]
        current = await _playlist_uris(music, item_id)
        count = len(current)

        if params.action == "add_tracks":
            if not params.uris:
                return error_result(
                    "'add_tracks' requires uris", error_code="missing_parameter"
                )
            if params.position is None or params.position > count:
                result = await _append_verified(music, item_id, params.uris, count)
                where = "end"
            else:
                # Insert = cut the tail, then append new tracks + old tail
                tail = current[params.position - 1 :]
                if len(set(tail)) != len(tail):
                    raise PlaylistEditError(
                        f"Tracks after position {params.position} include a "
                        "duplicate, which Music Assistant would drop when "
                        "re-adding them. Append instead, or remove the "
                        "duplicate first."
                    )
                await _remove_verified(
                    music, item_id, range(params.position, count + 1), count
                )
                result = await _append_verified(
                    music,
                    item_id,
                    [*params.uris, *tail],
                    params.position - 1,
                )
                lost = [u for u in tail if u not in result]
                if lost:
                    raise PlaylistEditError(
                        f"Insert failed to restore {len(lost)} existing tracks "
                        f"after position {params.position}. Missing URIs, in "
                        f"order: {lost}",
                        missing_uris=lost,
                    )
                where = f"position {params.position}"
            added = len(result) - count
            text = (
                f"Added {added} of {len(params.uris)} tracks to '{name}' at "
                f"{where} ({len(result)} total)"
            )
            if added < len(params.uris):
                text += (
                    ". Some were skipped: already in the playlist, unavailable "
                    "on its provider, or an album that expanded differently."
                )
            return action_result(
                text,
                action="add_tracks",
                playlist=brief,
                requested=len(params.uris),
                added=added,
                total_tracks=len(result),
            )

        if not params.positions:
            return error_result(
                f"'{params.action}' requires positions", error_code="missing_parameter"
            )
        bad = sorted(p for p in set(params.positions) if not 1 <= p <= count)
        if bad:
            return error_result(
                f"Positions out of range for '{name}' (1-{count}): {bad}. "
                "Call ma_playlist for current positions.",
                error_code="invalid_positions",
                invalid_positions=bad,
                total_tracks=count,
            )

        if params.action == "remove_tracks":
            result = await _remove_verified(music, item_id, params.positions, count)
            removed = count - len(result)
            return action_result(
                f"Removed {removed} tracks from '{name}' ({len(result)} remaining)",
                action="remove_tracks",
                playlist=brief,
                removed=removed,
                total_tracks=len(result),
            )

        # move_tracks
        if params.to_position is None:
            return error_result(
                "'move_tracks' requires to_position", error_code="missing_parameter"
            )
        moving = len(set(params.positions))
        max_to = count - moving + 1
        if params.to_position > max_to:
            return error_result(
                f"to_position must be 1-{max_to} when moving {moving} of {count} tracks",
                error_code="invalid_positions",
                max_to_position=max_to,
                total_tracks=count,
            )
        target = _plan_move(current, params.positions, params.to_position)
        result = await _rewrite_tail(music, item_id, current, target)
        if result != target:
            raise PlaylistEditError(
                "Reorder finished but the playlist does not match the requested "
                "order. Call ma_playlist to inspect it."
            )
        return action_result(
            f"Moved {moving} tracks in '{name}' to position {params.to_position}",
            action="move_tracks",
            playlist=brief,
            moved=moving,
            to_position=params.to_position,
            total_tracks=len(result),
        )
