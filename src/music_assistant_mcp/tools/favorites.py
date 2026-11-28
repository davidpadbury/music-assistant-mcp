"""Favorite tools for Music Assistant MCP server.

Favorites are per user and work the same for every media type, so one tool
covers tracks, albums, artists, playlists and radio stations. Favoriting an
item that is not in the library adds it to the library first.
"""

from collections.abc import Awaitable, Callable
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent
from music_assistant_client import MusicAssistantClient
from music_assistant_models.enums import MediaType
from music_assistant_models.errors import MusicAssistantError
from pydantic import BaseModel, Field

from ..client import tool_errors, with_reconnect
from .music import _media_brief
from .result import action_result, error_result
from .schemas import FavoritesPayload

FavoriteMediaType = Literal["artist", "album", "track", "playlist", "radio"]

# payload key, client listing method, media type
FAVORITE_KINDS: dict[str, tuple[str, str]] = {
    "artist": ("artists", "get_library_artists"),
    "album": ("albums", "get_library_albums"),
    "track": ("tracks", "get_library_tracks"),
    "playlist": ("playlists", "get_library_playlists"),
    "radio": ("radio", "get_library_radios"),
}


def _media_type_name(item) -> str:
    media_type = getattr(item, "media_type", None)
    return str(getattr(media_type, "value", media_type) or "unknown")


def _favorites_payload(
    fetched: dict[str, list], limit: int, offset: int
) -> dict[str, Any]:
    """Build the structured favorites listing from per-type fetches (limit+1)."""
    payload: dict[str, Any] = {"offset": offset, "limit": limit, "has_more": []}
    for media_type, (key, _) in FAVORITE_KINDS.items():
        items = fetched.get(media_type) or []
        payload[key] = [_media_brief(i, media_type) for i in items[:limit]]
        if len(items) > limit:
            payload["has_more"].append(media_type)
    return payload


def _format_favorites(payload: dict[str, Any]) -> str:
    lines = ["# Favorites\n"]
    found = False
    for media_type, (key, _) in FAVORITE_KINDS.items():
        items = payload.get(key) or []
        if not items:
            continue
        found = True
        lines.append(f"## {key.capitalize()}")
        for item in items:
            by = f" by {item['artist']}" if item.get("artist") else ""
            lines.append(f"- {item['name']}{by} `{item['uri']}`")
        if media_type in payload["has_more"]:
            next_offset = payload["offset"] + len(items)
            lines.append(f"- *More {key}: use `offset={next_offset}`*")
        lines.append("")
    if not found:
        lines.append("No favorites found.")
    lines.append("*Use the URIs with ma_play_media, or ma_favorite to remove them.*")
    return "\n".join(lines)


def register_tools(
    mcp: MCPServer, get_client: Callable[[], Awaitable[MusicAssistantClient]]
):
    """Register favorite tools with the MCP server."""

    class FavoriteInput(BaseModel):
        """Input for managing favorites."""

        action: Literal["add", "remove", "list", "add_now_playing"] = Field(
            description=(
                "'add' / 'remove' = favorite or unfavorite items (needs uris), "
                "'list' = show favorites (optional media_types, search, limit, "
                "offset), 'add_now_playing' = favorite what a player is playing "
                "right now (needs player_id; on radio it saves the current track)"
            )
        )
        uris: list[str] | None = Field(
            default=None,
            min_length=1,
            description=(
                "Media URIs from ma_search, ma_browse or ma_playlist: tracks, "
                "albums, artists, playlists or radio stations"
            ),
        )
        media_types: list[FavoriteMediaType] | None = Field(
            default=None, description="For list: types to include (default: all)"
        )
        search: str | None = Field(
            default=None, description="For list: only favorites whose name matches"
        )
        player_id: str | None = Field(
            default=None, description="For add_now_playing: player from ma_list_players"
        )
        limit: int = Field(
            default=25, ge=1, le=200, description="For list: maximum items per type"
        )
        offset: int = Field(
            default=0, ge=0, description="For list: items to skip per type"
        )

    @mcp.tool()
    @with_reconnect
    @tool_errors
    async def ma_favorite(
        params: FavoriteInput,
    ) -> Annotated[CallToolResult, FavoritesPayload]:
        """Favorite or unfavorite music, list favorites, or save what's playing.

        Works for tracks, albums, artists, playlists and radio stations.
        Search, browse and playlist results carry a `favorite` field showing
        the current state (true = favorite, false = disliked, null = neither
        or unknown).

        Examples:
        - Favorite a playlist: action="add", uris=["library://playlist/42"]
        - Favorite playlists only: action="list", media_types=["playlist"]
        - "I love this song": action="add_now_playing", player_id="kitchen"
        """
        client = await get_client()
        music = client.music

        if params.action == "list":
            types = params.media_types or list(FAVORITE_KINDS)
            fetched = {}
            for media_type in types:
                method = getattr(music, FAVORITE_KINDS[media_type][1])
                fetched[media_type] = await method(
                    favorite=True,
                    search=params.search,
                    limit=params.limit + 1,
                    offset=params.offset,
                    order_by="sort_name",
                )
            payload = _favorites_payload(fetched, params.limit, params.offset)
            return CallToolResult(
                content=[TextContent(type="text", text=_format_favorites(payload))],
                structured_content=payload,
            )

        if params.action == "add_now_playing":
            if not params.player_id:
                return error_result(
                    "'add_now_playing' requires player_id",
                    error_code="missing_parameter",
                )
            try:
                await client.players.add_currently_playing_to_favorites(
                    params.player_id
                )
            except MusicAssistantError as exc:
                return error_result(
                    f"Could not favorite what {params.player_id} is playing: {exc}",
                    error_code="nothing_playing",
                    player_id=params.player_id,
                )
            return action_result(
                f"Added what {params.player_id} is playing to favorites",
                action="add_now_playing",
                player_id=params.player_id,
            )

        if not params.uris:
            return error_result(
                f"'{params.action}' requires uris", error_code="missing_parameter"
            )

        results = []
        for uri in params.uris:
            results.append(await _apply(music, params.action, uri))
        done = [r for r in results if r["ok"]]
        verb = "Added to" if params.action == "add" else "Removed from"
        lines = [f"{verb} favorites: {len(done)} of {len(results)}"]
        for r in results:
            label = (r.get("item") or {}).get("name") or r["uri"]
            lines.append(f"- {label}: {'ok' if r['ok'] else r['error']}")
        return CallToolResult(
            content=[TextContent(type="text", text="\n".join(lines))],
            structured_content={
                "ok": len(done) == len(results),
                "action": params.action,
                "succeeded": len(done),
                "failed": len(results) - len(done),
                "results": results,
            },
        )

    async def _apply(music, action: str, uri: str) -> dict[str, Any]:
        """Favorite or unfavorite one URI, reporting a per-item outcome."""
        try:
            item = await music.get_item_by_uri(uri)
        except MusicAssistantError as exc:
            return {
                "uri": uri,
                "ok": False,
                "error": str(exc) or type(exc).__name__,
                "error_code": "not_found",
            }
        media_type = _media_type_name(item)
        if media_type not in FAVORITE_KINDS:
            return {
                "uri": uri,
                "ok": False,
                "error": f"{media_type} items can't be favorited here",
                "error_code": "unsupported_media_type",
            }

        if action == "remove" and getattr(item, "provider", None) != "library":
            return {
                "uri": uri,
                "ok": False,
                "error": "not in the library, so it isn't a favorite",
                "error_code": "not_in_library",
                "item": _media_brief(item, media_type),
            }
        try:
            if action == "add":
                await music.add_item_to_favorites(uri)
            else:
                await music.remove_item_from_favorites(
                    MediaType(media_type), str(item.item_id)
                )
        except MusicAssistantError as exc:
            return {
                "uri": uri,
                "ok": False,
                "error": str(exc) or type(exc).__name__,
                "error_code": "edit_failed",
                "item": _media_brief(item, media_type),
            }

        # Report the library record's state after the change
        try:
            item = await music.get_item_by_uri(uri)
        except MusicAssistantError:  # keep the pre-change item
            pass
        brief = _media_brief(item, media_type)
        want = action == "add"
        if bool(brief.get("favorite")) != want:
            return {
                "uri": uri,
                "ok": False,
                "error": "the change did not take effect",
                "error_code": "edit_failed",
                "item": brief,
            }
        return {"uri": uri, "ok": True, "item": brief}
