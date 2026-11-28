<div align="center">

# 🎶 Music Assistant MCP

**Let your AI assistant run the music in your home.**

An [MCP](https://modelcontextprotocol.io/) server for [Music Assistant](https://music-assistant.io/): play music on any
speaker, group rooms, manage queues, search every provider, and build playlists, all from a conversation.

[![CI](https://github.com/davidpadbury/music-assistant-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/davidpadbury/music-assistant-mcp/actions/workflows/ci.yml)
[![Docker](https://github.com/davidpadbury/music-assistant-mcp/actions/workflows/docker.yml/badge.svg)](https://github.com/davidpadbury/music-assistant-mcp/pkgs/container/music-assistant-mcp)
![Python](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

[Quick start](#-quick-start) · [Tools](#-tools) · [Workflows](#-workflows) · [Docker](#-docker) · [Contributing](CONTRIBUTING.md)

</div>

---

## ✨ What it can do

| | |
|---|---|
| 🔊 **Speakers & rooms** | See every player, set or nudge volume, group rooms for synced multi-room audio, switch inputs, make announcements |
| ▶️ **Playback** | Play, pause, skip, seek, and start any artist, album, track, playlist or radio station |
| 📜 **Queues** | Inspect what's up next, shuffle/repeat, reorder or remove items, move playback to another room |
| 🔎 **Discovery** | Search across all your providers (Spotify, Apple Music, Subsonic, radio...) and browse their libraries |
| 💿 **Playlists** | Create playlists, add tracks in order, insert, move, remove, rename, set a cover image, delete |
| ⭐ **Favorites** | Favorite tracks, albums, artists, playlists and stations, list them, or save the song that's playing |

Every read tool returns **typed, structured results** (with an advertised output schema) next to a readable summary,
and every change returns an assertable `ok` result with a machine-readable `error_code` when something is refused.

### 💬 Try asking

> *"Play some Bon Iver in the kitchen."*
>
> *"Group the living room and bedroom and turn them down to 30%."*
>
> *"What's playing in the office, and what's next?"*
>
> *"Make me a 'Late Night' playlist with ten mellow tracks, quietest first."*
>
> *"Move the music from the living room to the kitchen."*
>
> *"I love this song, save it."*

## 🚀 Quick start

**You'll need**

- A running [Music Assistant](https://music-assistant.io/) server
- A long-lived access token (**Settings → Users → Long-lived access token**)
- [uv](https://docs.astral.sh/uv/) installed

No installation needed: `uvx` runs the server straight from GitHub. Add this to your MCP client:

```json
{
  "mcpServers": {
    "music-assistant": {
      "command": "uvx",
      "args": [
        "--from", "git+https://github.com/davidpadbury/music-assistant-mcp",
        "music-assistant-mcp"
      ],
      "env": {
        "MUSIC_ASSISTANT_URL": "http://your-server:8095",
        "MUSIC_ASSISTANT_TOKEN": "your_token_here"
      }
    }
  }
}
```

<details>
<summary><b>Where does this go?</b></summary>

| Client | Config location |
|---|---|
| **Claude Desktop** | `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS)<br>`%APPDATA%\Claude\claude_desktop_config.json` (Windows) |
| **Claude Code** | `~/.claude.json`, or run `claude mcp add` (below) |
| **Cursor** | Settings → MCP |

For Claude Code from the command line:

```bash
claude mcp add music-assistant \
  -e MUSIC_ASSISTANT_URL=http://your-server:8095 \
  -e MUSIC_ASSISTANT_TOKEN=your_token_here \
  -- uvx --from git+https://github.com/davidpadbury/music-assistant-mcp music-assistant-mcp
```

</details>

### Configuration

| Variable | Default | Purpose |
|---|---|---|
| `MUSIC_ASSISTANT_URL` | *(required)* | Your Music Assistant server, e.g. `http://your-server:8095` |
| `MUSIC_ASSISTANT_TOKEN` | | Long-lived access token |
| `MCP_TRANSPORT` | `stdio` | `stdio`, or `streamable-http` for the modern protocol |
| `MCP_HOST` | `127.0.0.1` | Bind address when serving HTTP |
| `MCP_PORT` | `8844` | Port when serving HTTP |

## 🌐 Serving over HTTP

By default the server speaks **stdio**, which is limited to MCP protocol version `2025-11-25`. Proxies and clients that
only support the `2026-07-28` protocol need **streamable HTTP**:

```json
{
  "command": "uvx",
  "args": ["--from", "git+https://github.com/davidpadbury/music-assistant-mcp", "music-assistant-mcp"],
  "env": {
    "MUSIC_ASSISTANT_URL": "http://your-server:8095",
    "MUSIC_ASSISTANT_TOKEN": "your_token_here",
    "MCP_TRANSPORT": "streamable-http",
    "MCP_HOST": "127.0.0.1",
    "MCP_PORT": "8844"
  }
}
```

Run it as a long-lived process (shell, systemd, or a container), since unlike stdio it isn't spawned by the client,
and point your client or proxy at **`http://127.0.0.1:8844/mcp`**.

> [!WARNING]
> Keep `MCP_HOST` at `127.0.0.1` unless you deliberately want to expose the server on your network.

## 🐳 Docker

Prebuilt images are published to GitHub Container Registry as `ghcr.io/davidpadbury/music-assistant-mcp`
(tags `latest` and `sha-<commit>`). The image serves streamable HTTP on port `8844`.

```bash
docker run -d --name music-assistant-mcp -p 8844:8844 \
  -e MUSIC_ASSISTANT_URL=http://your-server:8095 \
  -e MUSIC_ASSISTANT_TOKEN=your_token_here \
  ghcr.io/davidpadbury/music-assistant-mcp
```

<details>
<summary><b>Docker Compose</b></summary>

```yaml
services:
  music-assistant-mcp:
    image: ghcr.io/davidpadbury/music-assistant-mcp:latest
    ports:
      - "8844:8844"
    environment:
      MUSIC_ASSISTANT_URL: http://your-server:8095
      MUSIC_ASSISTANT_TOKEN: your_token_here
    restart: unless-stopped
```

</details>

Set `MCP_TRANSPORT=stdio` to run the image in stdio mode instead. The token is read from the environment at runtime and
is never baked into the image.

## 🧰 Tools

### 🔊 Players

| Tool | Purpose |
|---|---|
| `ma_list_players` | List all speakers with volume, state, and group info |
| `ma_volume` | Set volume (0–100), adjust up/down, or mute/unmute a single player |
| `ma_group_volume` | Set or adjust volume for every player in a speaker group |
| `ma_group` | Group speakers together, or ungroup them |
| `ma_announce` | Play an announcement (spoken message or audio file) on a player |
| `ma_select_source` | Switch a player's input source (e.g. TV, AUX, Spotify) |

### 🎵 Playback

| Tool | Purpose |
|---|---|
| `ma_playback` | Play, pause, stop, toggle, next, previous, seek |
| `ma_play_media` | Play media URIs on a player: play now, replace, play next, or add to the queue |

### 📜 Queues

| Tool | Purpose |
|---|---|
| `ma_queue` | See queue contents, set shuffle/repeat, or clear the queue |
| `ma_queue_item` | Move or remove specific items in the queue |
| `ma_transfer_queue` | Move playback from one player to another |

### 🔎 Library

| Tool | Purpose |
|---|---|
| `ma_search` | Search for artists, albums, tracks, playlists, or radio stations |
| `ma_browse` | Browse provider content hierarchically (album URIs list their tracks) |

### 💿 Playlists

| Tool | Purpose |
|---|---|
| `ma_playlist` | List library playlists (optionally just editable ones), or show a playlist's tracks with positions |
| `ma_edit_playlist` | `create`, `add_tracks` (append or insert at a position), `remove_tracks`, `move_tracks`, `rename`, `set_image`, `delete` |

Playlist listings show each playlist's `favorite` state, and `favorites_only=true` lists just your favorites.

**Order is preserved.** Tracks are added in the order given, and `position` / `move_tracks` let you arrange them.

| | Append & remove | Insert, move, rename, image, delete |
|---|:---:|:---:|
| **Music Assistant playlists** (created without `provider`) | ✅ | ✅ |
| **Your Spotify / Subsonic / ... playlists** | ✅ | — |
| **Followed or generated playlists** | — | — |

Each playlist result says exactly what it supports via `allowed_actions` and `can_reorder`, so clients can check before
acting. When order matters, create a Music Assistant playlist.

<details>
<summary><b>How reordering works</b></summary>

Music Assistant itself can only append and remove playlist tracks. Inserts and moves therefore rewrite the playlist from
the first changed position onward, then read it back to verify the exact order. Edits near the top of a long playlist
take a moment longer. Cover images are linked by URL rather than uploaded, so the URL must stay reachable.

</details>

### ⭐ Favorites

| Tool | Purpose |
|---|---|
| `ma_favorite` | `add` or `remove` favorites by URI, `list` them by type, or `add_now_playing` to save what a player is playing |

Works for tracks, albums, artists, playlists and radio stations. Search, browse and playlist results carry a `favorite`
field, and add/remove report an outcome per URI. Favoriting something not yet in your library adds it there too.

## 🧭 Workflows

**Play music on a speaker**

```python
ma_list_players()  # → player ids
ma_search(query="Beatles Abbey Road")  # → album URI
ma_play_media(queue_id="living_room", media="spotify://album/xxx")
```

**Multi-room audio**

```python
ma_group(
    action="join", player_ids=["kitchen", "bedroom"], target_player_id="living_room"
)
# all three speakers now play in sync, led by the living room
```

**Add to what's playing**

```python
ma_search(query="Bohemian Rhapsody", media_types=["track"])
ma_play_media(queue_id="living_room", media="spotify://track/xxx", option="add")
```

**Build a playlist in order**

```python
ma_search(query="Bon Iver", media_types=["track"])  # → track URIs
ma_edit_playlist(action="create", name="Late Night")  # → library://playlist/42
ma_edit_playlist(
    action="add_tracks",
    playlist="library://playlist/42",
    uris=["...://track/a", "...://track/b", "...://track/c"],
)
ma_edit_playlist(
    action="move_tracks", playlist="library://playlist/42", positions=[3], to_position=1
)  # → c, a, b
```

**Favorites**

```python
ma_favorite(action="add", uris=["library://playlist/42"])
ma_favorite(action="list", media_types=["playlist"])
ma_favorite(action="add_now_playing", player_id="kitchen")  # on radio, saves the track
```

**Quick controls**

```python
ma_playback(queue_id="living_room", command="pause")
ma_playback(queue_id="living_room", command="next")
ma_volume(player_id="living_room", level=50)
ma_transfer_queue(
    source_queue_id="living_room", target_queue_id="kitchen"
)  # carries on where it left off
```

## 🔑 IDs at a glance

| ID | Identifies | Where to get it |
|---|---|---|
| `player_id` | A speaker, e.g. `living_room` | `ma_list_players` |
| `queue_id` | A player's queue (usually the same as `player_id`) | `ma_list_players` |
| `item_id` | A track in a queue | `ma_queue` |
| URI | A media item, e.g. `spotify://track/abc123` | `ma_search`, `ma_browse` |
| `position` | A track's 1-based place in a playlist (shifts after edits) | `ma_playlist` |

> [!TIP]
> Start with `ma_list_players` to discover speakers, search before playing, and use `option="add"` with
> `ma_play_media` to queue music without interrupting what's playing. In a group, `target_player_id` becomes the leader.

## 🤝 Contributing

Development setup, checks, integration tests and the commit hooks that keep personal information out of this public
repo are all covered in [CONTRIBUTING.md](CONTRIBUTING.md).

## 📄 License

[MIT](LICENSE) © David Padbury
