"""Typed output schemas for structured tool results.

Return annotations on the read tools reference these models, so the schema
is advertised in `tools/list` outputSchema and every structured_content
payload is validated against them before going on the wire.
"""

from pydantic import BaseModel, Field


class PlayerBrief(BaseModel):
    """Machine-readable player state."""

    player_id: str
    name: str | None = None
    available: bool | None = None
    volume_level: int | None = None
    volume_muted: bool | None = None
    state: str | None = None
    group_members: list[str] = []
    synced_to: str | None = None
    active_source: str | None = None
    active_source_name: str | None = None


class PlayersPayload(BaseModel):
    """Result of ma_list_players."""

    players: list[PlayerBrief]


class MediaBrief(BaseModel):
    """Machine-readable media item (search result)."""

    name: str | None = None
    uri: str | None = None
    media_type: str
    artist: str | None = Field(
        default=None,
        description="Primary artist name (first of `artists`). Prefer this scalar over the list.",
    )
    artists: list[str] = Field(
        default=[],
        description="All artist names, in order. This is a LIST, not a scalar.",
    )
    album: str | None = None
    favorite: bool | None = Field(
        default=None,
        description="true = favorite, false = disliked, null = neither or unknown",
    )
    provider: str | None = Field(
        default=None,
        description=(
            "Playlists only: backing provider domain, e.g. 'builtin' "
            "(Music Assistant) or 'spotify'"
        ),
    )
    is_editable: bool | None = Field(
        default=None, description="Playlists only: whether you can edit it"
    )
    allowed_actions: list[str] | None = Field(
        default=None,
        description="Playlists only: ma_edit_playlist actions it supports",
    )
    can_reorder: bool | None = Field(
        default=None,
        description="Playlists only: supports move_tracks / add_tracks position",
    )


class SearchPayload(BaseModel):
    """Result of ma_search."""

    query: str
    artists: list[MediaBrief] = []
    albums: list[MediaBrief] = []
    tracks: list[MediaBrief] = []
    playlists: list[MediaBrief] = []
    radio: list[MediaBrief] = []


class QueueSettings(BaseModel):
    """Machine-readable queue settings."""

    shuffle: bool | None = None
    repeat: str | None = None
    autoplay: bool | None = None
    smart_shuffle: bool | None = None
    smart_fades: bool | None = None
    crossfade: bool | None = None


class QueueItemBrief(BaseModel):
    """Machine-readable queue item."""

    index: int
    queue_item_id: str | None = None
    name: str | None = None
    uri: str | None = None
    duration: int | None = None


class NowPlaying(BaseModel):
    """Machine-readable currently-playing item."""

    queue_item_id: str | None = None
    name: str | None = None
    artist: str | None = Field(
        default=None,
        description="Primary artist name (first of `artists`). Prefer this scalar over the list.",
    )
    artists: list[str] = Field(
        default=[],
        description="All artist names, in order. This is a LIST, not a scalar.",
    )
    index: int | None = None


class QueuePayload(BaseModel):
    """Machine-readable queue state."""

    queue_id: str
    total_items: int
    offset: int
    limit: int
    has_more: bool
    state: str | None = None
    is_playing: bool = False
    settings: QueueSettings
    now_playing: NowPlaying | None = None
    items: list[QueueItemBrief] = []


class QueueResult(BaseModel):
    """Result of ma_queue."""

    queue: QueuePayload | None = None


class BrowseItem(BaseModel):
    """Machine-readable browse entry (folder or media item)."""

    name: str
    path: str | None = None
    uri: str | None = None
    type: str | None = None


class BrowsePayload(BaseModel):
    """Result of ma_browse."""

    path: str | None = None
    total: int
    offset: int
    limit: int
    kind: str = "browse"
    folders: list[BrowseItem] = []
    media: list[BrowseItem] = []


class PlaylistBrief(BaseModel):
    """Machine-readable playlist."""

    name: str | None = None
    uri: str | None = None
    item_id: str
    provider: str | None = Field(
        default=None,
        description="Backing provider domain, e.g. 'builtin' (Music Assistant) or 'spotify'",
    )
    owner: str | None = None
    image_url: str | None = Field(
        default=None, description="Cover image URL, if the playlist has one"
    )
    favorite: bool | None = Field(
        default=None,
        description="true = favorite (toggle with ma_favorite), false = disliked",
    )
    is_editable: bool = False
    allowed_actions: list[str] = Field(
        default=[],
        description=(
            "ma_edit_playlist actions this playlist supports; empty if read-only. "
            "Music Assistant playlists allow all; other providers only "
            "add_tracks (append) and remove_tracks."
        ),
    )
    can_reorder: bool = Field(
        default=False,
        description="Whether move_tracks and add_tracks with position are supported",
    )


class PlaylistTrack(BaseModel):
    """Machine-readable playlist track."""

    position: int = Field(description="1-based position in the playlist")
    name: str | None = None
    uri: str | None = None
    artist: str | None = Field(
        default=None,
        description="Primary artist name (first of `artists`). Prefer this scalar over the list.",
    )
    artists: list[str] = Field(
        default=[],
        description="All artist names, in order. This is a LIST, not a scalar.",
    )
    album: str | None = None
    duration: int | None = None


class PlaylistPayload(BaseModel):
    """Result of ma_playlist: a playlist listing, or one playlist's tracks."""

    kind: str = Field(description="'list' (playlists) or 'tracks' (one playlist)")
    playlist: PlaylistBrief | None = None
    total: int | None = Field(
        default=None, description="Track count (tracks kind only)"
    )
    offset: int
    limit: int
    has_more: bool
    playlists: list[PlaylistBrief] = []
    tracks: list[PlaylistTrack] = []


class FavoriteOutcome(BaseModel):
    """Per-URI result of ma_favorite add/remove."""

    uri: str
    ok: bool
    error: str | None = None
    error_code: str | None = Field(
        default=None,
        description="not_found, not_in_library, unsupported_media_type or edit_failed",
    )
    item: MediaBrief | None = Field(
        default=None, description="The library item after the change"
    )


class FavoritesPayload(BaseModel):
    """Result of ma_favorite.

    action='list' fills the per-type lists; add/remove fill ok/results;
    add_now_playing fills ok/player_id.
    """

    ok: bool | None = Field(
        default=None, description="add/remove/add_now_playing: all succeeded"
    )
    action: str | None = None
    error: str | None = None
    error_code: str | None = Field(
        default=None, description="missing_parameter or nothing_playing"
    )
    player_id: str | None = None
    succeeded: int | None = None
    failed: int | None = None
    results: list[FavoriteOutcome] = []
    offset: int | None = None
    limit: int | None = None
    has_more: list[str] = Field(
        default=[], description="list: media types with more favorites past this page"
    )
    artists: list[MediaBrief] = []
    albums: list[MediaBrief] = []
    tracks: list[MediaBrief] = []
    playlists: list[MediaBrief] = []
    radio: list[MediaBrief] = []
