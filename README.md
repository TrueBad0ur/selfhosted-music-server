# Navidrome Self-Hosted

## TODO

- [ ] **AcoustID fingerprinting** — identify tracks by audio content via MusicBrainz/AcoustID API. Flag files where actual audio does not match tagged artist. Requires `fpcalc` (chromaprint) in Dockerfile + AcoustID API key.
- [x] **Refactoring** - split all there python functions into separate files
---


Self-hosted music server based on [Navidrome](https://www.navidrome.org/) with [AudioMuse-AI](https://github.com/NeptuneHub/AudioMuse-AI) integration for library analysis, instant mix, and similar track discovery, plus a metadata-cleanup/download pipeline and a small web UI for searching, downloading, and fixing the library from a browser.

## Repository Structure

```
.
├── application/
│   ├── docker-compose.yml   # Navidrome + AudioMuse-AI + nginx + web (Authentik SSO via NPM)
│   ├── .env                 # local secrets/config (gitignored)
│   ├── web/                 # Flask web UI (search/download/library/cleanup) at /tools/
│   ├── nginx/               # proxy config + injected SSO scripts/assets
│   ├── scripts/             # Yandex Cloud S3 sync
│   ├── audiomuse-patch/     # patched AudioMuse-AI image
│   ├── data/                # Navidrome DB + plugins (audiomuseai.ndp)
│   ├── incoming/            # staged uploads before publish
│   └── music/               # music library (MUSIC_DIR, not in git)
└── prepare/                 # Metadata checker, fixer, and downloader (single Docker image)
    ├── app/                 # All Python source
    └── tests/               # unittest suite
```

---

## Quick Start

### 1. Download music (optional)

```bash
cd prepare
cp .env.example .env   # first time only: set MUSIC_DIR=/path/to/your/music
docker compose run --rm prepare /music --download-album "Rammstein" "Mutter"
```

See [Downloading Music](#downloading-music--download_musicpy) for full details.

### 2. Prepare music metadata

```bash
cd prepare
docker compose run --rm prepare /music         # dry-run
docker compose run --rm prepare /music --fix   # apply fixes
```

### 3. Configure the stack

```bash
cd application
cp .env.example .env
```

`.env` (the SSO-gated `/tools/` UI additionally needs `MUSIC_PROXY_AUTH_SECRET`,
matching the value configured in the Authentik-aware reverse proxy — see `.env.example`):
```env
NAVIDROME_USER=admin
NAVIDROME_PASSWORD=yourpassword
LASTFM_APIKEY=your_key
LASTFM_SECRET=your_secret
POSTGRES_PASSWORD=yourdbpassword
```

### 4. Add the AudioMuse-AI plugin

Download `audiomuseai.ndp` from [AudioMuse-AI-NV-plugin releases](https://github.com/NeptuneHub/AudioMuse-AI-NV-plugin/releases) → place in `application/data/plugins/`.

### 5. Start

```bash
cd application
./start.sh
```

| Service | Port | Notes |
|---|---|---|
| Navidrome | 4533 | Also reachable directly, bypassing nginx/SSO |
| AudioMuse-AI | 8000 | |
| nginx (front proxy) | 8082 | Entry point for `/tools/` Web UI + Authentik-SSO-gated Navidrome |
| Web UI (`web`) | — | Internal only, reached as `web:8091` through nginx at `/tools/` |

### Authentication

The stack has no OAuth client of its own. Browser access is forward-authenticated by
**Authentik** in the reverse proxy, which sends `X-Authentik-*` headers together with
`X-MUSIC-Proxy-Secret`. `music_nginx` trusts the email only when that secret matches
`MUSIC_PROXY_AUTH_SECRET`, then passes it to Navidrome as `Remote-User`; without a match
the request is treated as unauthenticated. `/rest/*` bypasses SSO for Subsonic clients,
and Navidrome's local `admin` login remains break-glass. `/tools/*` requires an Authentik
identity: page loads redirect to `/`, while background API calls get a bare 401.
`/oauth2/start` is a compatibility redirect to the Authentik outpost
(`/outpost.goauthentik.io/start`) for existing Tempo builds; logout goes through
`/outpost.goauthentik.io/sign_out`.

### 6. Configure plugin in Navidrome

**Settings → Plugins → AudioMuse-AI** → enable → URL: `http://audiomuse-flask:8000`

### 7. Run Analysis

1. Open `http://<server>:8000`
2. **Start Analysis** — scans audio features (runs in background)
3. **Clustering** — groups tracks, creates Navidrome playlists
4. Instant Mix / Radio / Similar Artists appear on tracks

> After adding new tracks: re-run **Analysis** only. Clustering is optional.

### Analysis & Clustering Parameters

Open `http://<server>:8000` to configure. Values below were tuned on a ~6.5k-track
library; the current library is ~21.6k tracks, so expect to re-tune playlist counts.

**Analysis Parameters**

| Parameter | Value |
|---|---|
| Number of Recent Albums | 5 |
| Top N Moods | 6 |

**Clustering Parameters**

| Parameter | Value | Notes |
|---|---|---|
| Clustering Algorithm | K-Means | most stable for 5k+ tracks |
| TOP Playlist Number | 20 | 20 playlists total |
| Clustering Runs | 10 | quality/speed balance |
| Max Distance | 0.65 | similarity radius |
| Max Songs Per Cluster | 0 | unlimited |
| PCA Components Min | 10 | |
| PCA Components Max | 40 | |
| Min Songs Per Genre for Stratification | 25 | |
| Stratified Sampling Target Percentile | 75 | |
| Use Embeddings for Clustering | false | uses standard audio features (BPM, key, energy); true only when CLAP_ENABLED=true in .env and Analysis re-run |

**Score Weights** (each group sums to 1.0)

| Parameter | Value |
|---|---|
| Diversity Score Weight | 0.4 |
| Purity Score Weight | 0.6 |
| Other Feature Diversity Weight | 0.4 |
| Other Feature Purity Weight | 0.6 |
| Silhouette Score Weight | 0.4 |
| Davies-Bouldin Score Weight | 0.3 |
| Calinski-Harabasz Score Weight | 0.3 |

**K-Means Specific**

| Parameter | Value |
|---|---|
| Min Clusters | 15 |
| Max Clusters | 50 |

> After changing clustering parameters re-run **Clustering** (Analysis not needed).

> **CLAP** (Contrastive Language-Audio Pretraining) — Microsoft neural model that semantically
> understands audio content. With CLAP, clustering is based on actual sound rather than just
> tags/metadata. Requires AVX2 CPU support and `CLAP_ENABLED=true` in `application/.env`.
> The UI checkbox "Use Embeddings for Clustering" is independent — when CLAP is disabled it
> falls back to standard audio features. To enable: set `CLAP_ENABLED=true`, restart the stack,
> re-run **Analysis** to recompute embeddings, then re-run **Clustering**.
> If mixes are too diverse — raise Purity Score Weight to 0.7, lower Max Clusters to 35.

---

## Last.fm API

Last.fm is optional. With `LASTFM_APIKEY` configured, the Web UI and downloader use it as an
additional catalog source, and Navidrome enables its Last.fm agent for artist metadata and
scrobbling.

Create an API account at <https://www.last.fm/api/account/create>:

| Field | Value |
|---|---|
| Application name | `selfhosted-music-server` |
| Application description | Self-hosted Navidrome music server and library tools |
| Callback URL | `https://<your-domain>/api/lastfm/link/callback` |
| Application homepage | `https://<your-domain>/` |

If the form rejects the path in Callback URL, use `https://<your-domain>/` — Navidrome sends
its link callback dynamically (`/api/lastfm/link/callback?uid=...`) when a user connects their
Last.fm account.

Put the generated values in `application/.env`:

```env
LASTFM_APIKEY=your_api_key
LASTFM_SECRET=your_shared_secret
```

`LASTFM_SECRET` is needed by Navidrome for account linking/scrobbling; catalog lookups only use
`LASTFM_APIKEY`. Restart `navidrome`, `web`, and rebuild/re-run `prepare` after changing it.

---

## External Setup

The current deployment is a single host; this section is kept for an optional split of
Navidrome and AudioMuse-AI across machines.

> **Proxmox:** AudioMuse-AI requires AVX2 — set VM CPU type to `host` in Hardware → Processors.

### Music machine

Use the same `application/docker-compose.yml` but remove the `audiomuse-flask`, `audiomuse-worker`, `redis`, and `postgres` services — keep `navidrome`, plus `nginx`/`web` if you want the Authentik-SSO-gated `/tools/` Web UI (see [Web UI](#web-ui--applicationweb) below; drop all three if you don't need it and just want plain Navidrome).

In Navidrome plugin settings, point the AudioMuse-AI URL to the AI machine: `http://<AI_MACHINE_IP>:8000`

`.env` only needs the Navidrome credentials (`NAVIDROME_USER`,
`NAVIDROME_PASSWORD`). Add `MUSIC_PROXY_AUTH_SECRET` from `.env.example` if
running the Web UI stack; NPM injects `X-MUSIC-Proxy-Secret` and the
`X-Authentik-*` headers after Authentik authentication.

### AI machine

Use the same `application/docker-compose.yml` but remove `navidrome`, `nginx`, and `web` — keep only `audiomuse-flask`, `audiomuse-worker`, `redis`, and `postgres`.

`NAVIDROME_URL` is hardcoded per service in `docker-compose.yml` — change it in both
`audiomuse-flask` and `audiomuse-worker` to point at the music machine:
```yaml
NAVIDROME_URL: "http://192.168.1.XXX:4533"
```

`.env` still provides the credentials and model settings:
```env
NAVIDROME_USER=admin
NAVIDROME_PASSWORD=yourpassword
POSTGRES_PASSWORD=yourdbpassword
AI_MODEL_PROVIDER=NONE
CLAP_ENABLED=true
```

```bash
docker compose build && docker compose up -d
```


---

## Android Client — Tempo

[TrueBad0ur/tempo](https://github.com/TrueBad0ur/tempo) is a personal fork of the (now
unmaintained) [CappielloAntonio/tempo](https://github.com/CappielloAntonio/tempo) Subsonic
client. Changes are all server-integration oriented:

- a 4th **Web** button in the bottom nav, next to Home/Library/Download, that opens
  `<your-server-address>/tools/` in a Trusted Web Activity (falls back to a plain Custom
  Tab when Digital Asset Links don't verify) — no server address is hardcoded
- **Sign in with Google** on the server-signup screen: `<server>/oauth2/start` (compatibility redirect to `/outpost.goauthentik.io/start`) → the Web UI's
  `/tools/oauth-handoff` → `tempo://oauth-callback` with a Navidrome Subsonic token/salt,
  so the user never types a password

See that repo's `BUILDING.md` for how to build and sign it.

---

## Web UI — application/web/

A small Flask app (`application/web/web.py` + `static/index.html`) served at `/tools/`, behind
the same Authentik SSO as the rest of the stack. Tabs:

- **Search** — search an artist, browse their popular albums (Last.fm when configured, plus
  MusicBrainz, Deezer, iTunes, 4words), download any of them.
- **Library** — browse what's already on disk; per-album "check missing" against the catalog,
  fill in gaps, and preview/replace an individual track's source.
- **Downloads** — live log of running/finished download jobs.
- **Cleanup** — run `prepare_music.py` preview/fix from the browser, plus a **Navidrome catalog
  duplicates** panel (see below).
- **Upload** — drag-and-drop staged uploads into the library (goes through the same tag-cleanup
  pipeline as `intake.py`).

Any album download (Search or Library) has a per-row **"Allow partial"** checkbox — same meaning
as `download_music.py --allow-partial`.

```bash
cd application
docker compose build web && docker compose up -d web
```

### Navidrome catalog duplicates

Overlapping rescans fired close together right after a fresh publish can race Navidrome's own
scanner into inserting the same track path twice — each row is individually valid (the file
really exists), so a normal rescan doesn't notice or merge them. Detected/fixed via
`prepare_music.py --navidrome-dupes-only [--fix]` or the Cleanup tab's button; fixing writes
directly to Navidrome's SQLite DB (`NAVIDROME_DB_PATH`, mounted read-write) using its own
WAL-mode locking, so the service doesn't need to be stopped.

---

## Music Metadata — prepare_music.py

Checks and fixes common metadata issues before adding tracks to Navidrome.

### Checks

| Issue | Fix |
|---|---|
| Broken encoding (cp1251 as latin-1) | Re-encodes field |
| Site watermarks in tags/filename (`[muzmo.ru]`) | Strips from tags and renames file |
| Broken chars (□ U+FFFD) | Strips from all fields |
| Multiple artists in one field (`;` `/` `,` `feat.`) | Splits into multi-value tag |
| Artist prefix in title tag (`Artist - Title`) | Strips prefix, sets correct title |
| Unknown artist | Extracts from directory path or filename |
| Wrong album / albumartist | Forces from directory structure |
| Artist tag case mismatch (e.g. `ПОРНОфИЛЬМЫ` vs folder `Порнофильмы`) | Forces exact folder name |
| Junk ID3 frames (COMM spam, USLT embedded lyrics, TPOS disc number) | Deletes frames |
| Variant filenames (duplicate with `(1)` suffix etc.) | Flags for manual review |
| Duplicate tracks in album (same title slug, different file) | Keeps better quality (format → bitrate), deletes worse |
| Mixed-format album (mp3 + flac in one folder) | Transcodes to the best available format |
| Wrong track numbers (validated against catalog tracklists) | Renumbers from catalog order |
| Missing tracks (in catalog tracklist but not on disk) | Reports `[MISSING]`; fetch via the Web UI or downloader, then re-run `--fix` |
| Bonus/live/remix tracks missing from catalogs | Flagged as `[MISSING/BONUS]`, not downloaded |

> **USLT** (embedded lyrics) always indicates a lyric-video yt-dlp download — verify the audio content.

### Usage

```bash
cd prepare
cp .env.example .env   # set MUSIC_DIR

docker compose run --rm prepare /music                   # dry-run (all checks)
docker compose run --rm prepare /music --fix             # apply all fixes
docker compose run --rm prepare /music --fix --encoding-only
docker compose run --rm prepare /music --fix --artists-only
docker compose run --rm prepare /music --fix --album-only
docker compose run --rm prepare /music --fix --formats-only
docker compose run --rm prepare /music --fix --tracknums-only
docker compose run --rm prepare /music --fix --singles-only
docker compose run --rm prepare /music --fix --variants-only
```

After editing `prepare_music.py`, rebuild:
```bash
cd prepare && docker compose build && docker compose run --rm prepare /music
```

### Missing track download

`--fix` reports missing tracks but never downloads them. Use the Web UI's
missing-track analysis and **Fill** actions, or `download_music.py`, to fetch
them; re-run `--fix` afterwards to apply corrected track numbers.

Bonus/live/remix/acoustic tracks are not downloaded (flagged as `[MISSING/BONUS]`).

### Downloading new albums

```bash
# Download a specific album
docker compose run --rm prepare /music --download-album "Порнофильмы" "Как В Последний Раз"

# Download all albums for an artist
docker compose run --rm prepare /music --download-album "Порнофильмы" --all-albums
```

Album folders are created automatically as `Artist/YYYY - Album/`. After downloading, run `--fix` to normalize tags.

### Skipping an album

Place a `.skip` file inside an album folder to exclude it from track-number checks and downloads entirely:

```bash
touch "/music/Artist/Album/.skip"
```

Useful when the local files intentionally diverge from catalog tracklists (e.g. manually curated version, local recordings).

### Keeping remix tracks

By default, cleanup (`scan_variants`/`scan_duplicates`) always drops a remix track in favor of the plain original. Place a `.keep-remixes` file inside an album folder to opt that album out — its remixes are then left alone (never grouped with, or preferred against, the original) while every other variant type (live, instrumental, demo, etc.) is still cleaned up as usual:

```bash
touch "/music/Artist/Album/.keep-remixes"
# or via CLI:
docker compose run --rm prepare /music/Artist/Album --keep-remixes
docker compose run --rm prepare /music/Artist/Album --unset-keep-remixes
```

When downloading a new album, pass `--keep-remixes` to `download_music.py` (or check "remixes" in the web UI, both in Search and per-album in Library) to set the marker automatically after publish.

### Playlist-style folders (loose collections of unrelated singles)

A folder directly under the library root with audio files but no album subfolder (`Artist/track.mp3` instead of `Artist/Album/track.mp3`) is normally ambiguous: cleanup can't tell if it's one artist's own release or an unrelated grab-bag of singles (e.g. anime OP/ED themes grouped by series, each track its own artist/year). Place a `.playlist` file inside such a folder to mark it as the latter:

```bash
touch "/music/SomeCollection/.playlist"
```

Effects: `album` is forced to the folder name (like the built-in `EXCLUDE_DIRS` playlist folders) but each track's own `artist`/`albumartist` tag is left untouched, and the folder is skipped entirely by year normalization (`scan_album_years` no longer forces every track to share one year). Without this marker, cleanup treats the folder as a malformed 2-level album path and derives `albumartist` from the library root's own directory name instead.

### Directory structure for album/albumartist detection

```
music/
├── Artist/
│   ├── Album/
│   │   └── track.mp3    →  album=Album, albumartist=Artist
│   └── Singles/         ← transient: --fix dissolves it into Artist/TrackName/
├── All/                 ← playlist folder
└── SomeCollection/      ← .playlist-marked loose singles collection
```

Tracks in playlist folders get `album` forced to the folder name to avoid polluting real albums. To add more playlist folders edit `EXCLUDE_DIRS` in `prepare/app/common.py`.

---

## Downloading Music — download_music.py

Downloads tracks from YouTube via [yt-dlp](https://github.com/yt-dlp/yt-dlp), using Last.fm
(when configured), MusicBrainz, Deezer, iTunes, and 4words for metadata and track listings.

### Prerequisites

The supported way to run the downloader is the prepare Docker image — it already contains
Python 3.12, yt-dlp, ffmpeg, and mutagen. Running `python3 prepare/app/download_music.py`
directly also works if those are installed locally, but that is not the deployment path.

### Setup

`prepare/.env` already contains `MUSIC_DIR`; no metadata API key is required, though
`LASTFM_APIKEY` enables Last.fm as an additional catalog source. MusicBrainz and Cover Art
Archive are the canonical sources; Deezer, iTunes, and 4words provide ranking and independent
verification.

### Usage

From `prepare/`, define a helper that runs the downloader inside the container (all examples
below assume it):

```bash
cd prepare
dm() { docker compose run --rm --entrypoint python3 prepare download_music.py "$@"; }
```

```bash
# List all albums for an artist
dm --artist "Rammstein"

# Download a full album (auto-creates music/Artist/Year - Album/ folder)
dm --album "Rammstein" "Mutter" --out /music

# Download into an exact folder (skips tracks already present)
dm --album "Rammstein" "Mutter" --dest /music/Rammstein/Mutter

# Download a single track into a folder
dm --track "Rammstein" "Du hast" --out /music/Rammstein/Mutter

# Dry-run — show what would be downloaded without doing anything
dm --album "Rammstein" "Mutter" --dest /music/Rammstein/Mutter --dry-run

# Publish whatever tracks succeed even if some fail, instead of discarding the whole album
dm --album "Rammstein" "Mutter" --out /music --allow-partial

# Pick a specific catalog when sources disagree on the tracklist
dm --album "Rammstein" "Mutter" --out /music --catalog-source musicbrainz
```

### How it works

1. Tracklist is verified against multiple catalogs (Last.fm when configured, MusicBrainz, Deezer, iTunes, 4words) and requires either agreement between two of them or an explicit `--catalog-source` pick — avoids publishing a wrong/incomplete tracklist from a single bad source.
2. Compares against files already in `--dest` using slug-normalized matching (ignores case, punctuation, spaces, transliteration) — existing tracks are skipped.
3. For each missing track: searches YouTube (+YouTube Music, SoundCloud, Zaycev, Pesni.me), scores candidates on title/artist/duration match, downloads the best one as MP3 via yt-dlp/ffmpeg. Cyrillic and Japanese katakana titles are transliterated to romaji for matching against romanized upload titles; kanji titles fall back to duration + the artist's own YouTube "Topic" channel. Reaction, concert, karaoke, cover, remix and live variants are rejected unless requested; catalog durations are enforced when available.
4. All tracks stage into a hidden temp folder first — the whole album is only moved into place once **every** track succeeds (pass `--allow-partial` to publish whatever did succeed instead). A lock file prevents two concurrent runs (a web click + a manual CLI run) from both redownloading the same album.
5. Writes canonical `artist`, `title`, `album`, `year`, `albumartist` ID3 tags — albumartist and filenames are derived from the artist's actual folder name, not the catalog's spelling, so a folder like "Junko Ohashi" never ends up with files tagged "大橋純子".

### After downloading

Always run `prepare_music.py --fix` after downloading a batch — it normalizes album/albumartist tags from the folder structure and strips any leftover YouTube metadata:

```bash
cd prepare
docker compose run --rm prepare /music --fix
```

The prepare/Web UI download paths request a rescan automatically. If you need one manually
(Settings → Scan Library), or via API:
```bash
curl "http://localhost:4533/rest/startScan?u=admin&p=PASSWORD&v=1.16.1&c=myapp&f=json"
```

### File naming

Files are saved as `Artist - Title.mp3` inside the destination folder. The folder structure Navidrome uses for grouping is:

```
music/
└── ArtistName/
    └── AlbumName/          # or "YYYY - AlbumName" when year is known
        └── Artist - Title.mp3
```

### Skip logic

A track is skipped if a file whose name (after stripping the `Artist - ` prefix) slug-matches the catalog track title. This means `Rammstein - Du Hast.mp3` and `rammstein - du hast.flac` are both treated as present — the script won't re-download.

### Known limitations

- YouTube search may not find very obscure tracks or ones with unusual titles
- When the catalog has no expected duration, candidates longer than 10 minutes are filtered out
  (catches full-album uploads misidentified as singles) — this can miss legitimate long tracks
  like live recordings
- The script downloads one track at a time sequentially (no parallel downloads)
- Kanji-titled tracks with no katakana and no candidate on the artist's own YouTube "Topic" channel can't be matched at all (no kanji→romaji dictionary) — those need a manual `--catalog-source` retry or are simply unavailable under a matchable title
- YouTube uses yt-dlp's default player client; on a 403 media error the downloader retries
  with `tv_embedded`. Keeping a specific client pinned is fragile because YouTube changes them.
- SoundCloud tracks that are DRM-protected cannot be downloaded by yt-dlp (it skips them).
- ZAYCEV.NET's search API currently returns trending results for multi-word queries;
  single-word queries still work.
- PESNI.ME is currently unreachable (DNS lookup fails), so that source returns no candidates.

### Docker

Downloading is built into the prepare container:

```bash
cd prepare
docker compose run --rm prepare /music --download-album "Rammstein" "Mutter"
```

---

## Yandex Cloud S3 Sync

`application/scripts/sync.sh` syncs the music library to Yandex Cloud Object Storage (ICE storage class) using `rclone`. Syncs directory by directory to keep memory usage low.

### Setup

```bash
sudo apt install rclone
```

`~/.config/rclone/rclone.conf`:
```ini
[yandex]
type = s3
provider = Other
access_key_id = <Access Key ID>
secret_access_key = <Secret Key>
region = ru-central1
endpoint = storage.yandexcloud.net
```

```bash
rclone lsd yandex:   # verify access
```

```bash
cd /path/to/selfhosted-music-server
cp application/scripts/sync.conf.example application/scripts/sync.conf
nano application/scripts/sync.conf
```

```bash
LOGFILE="/path/to/selfhosted-music-server/application/logs/s3_sync-$(date).log"
RCLONE="/usr/bin/rclone"
REMOTE="yandex"
BUCKET="bucket-name"
SRC="/path/to/selfhosted-music-server/application/music/"
```

### Run

```bash
bash application/scripts/sync.sh
```

Cron (as user):
```bash
crontab -e
0 10 * * 3 /path/to/selfhosted-music-server/application/scripts/sync.sh
```

Page cache flush (as root):
```bash
sudo crontab -e
0 4 * * * sync && echo 3 > /proc/sys/vm/drop_caches
```

### Download from S3

```bash
rclone copy yandex:bucket-name /path/to/music --progress
```

For large libraries use `screen` or `tmux`.

---

## Navidrome Maintenance

### Clear cache

`cache/` is owned by Navidrome's internal user — `rm` requires sudo:

```bash
docker compose stop navidrome
sudo rm -rf ./cache/*
sudo chown -R 1000:1000 ./cache
docker compose start navidrome
```

### Clean up stale DB entries

After metadata fixes Navidrome may retain duplicate `(path, folder_id)` rows.
Use the Web UI **Catalog dupes** action, or from `prepare/`:

```bash
docker compose run --rm prepare /music --navidrome-dupes-only
```

The CLI checks the live database read-only; add `--fix` to remove duplicate rows.
Trigger a rescan separately afterwards (the Web UI button does both).

### Rebuild library database

If cleanup isn't enough — full reindex:

```bash
docker compose stop navidrome
rm -f ./data/navidrome.db ./data/navidrome.db-wal ./data/navidrome.db-shm
docker compose start navidrome
```

> ⚠️ **Deletes all users, passwords, play counts, ratings, and playlists.** Only use on a fresh setup.

---

## Known Issues & Fixes

### AudioMuse-AI: `AttributeError: 'Job' object has no attribute 'get_id'`

Upstream RQ bug. Fixed automatically by `audiomuse-patch/Dockerfile` during image build.

---

### Navidrome: `converting NULL to string is unsupported` (probe_data)

Occurs on PR-5044 build when database was created on an older version.

```bash
docker exec -it navidrome sqlite3 /data/navidrome.db \
  "UPDATE media_file SET probe_data = '' WHERE probe_data IS NULL;"
docker compose restart navidrome
```

---

### AudioMuse-AI: SIGILL (exit code 132)

Requires AVX2. In Proxmox: VM → Hardware → Processors → CPU type: `host`.

---

## Environment Variables

| Variable | Description |
|---|---|
| `NAVIDROME_USER` | Navidrome username |
| `NAVIDROME_PASSWORD` | Navidrome password |
| `LASTFM_APIKEY` | Last.fm API key (catalog search + Navidrome Last.fm agent) |
| `LASTFM_SECRET` | Last.fm shared secret (Navidrome scrobbling/linking) |
| `DOCKER_DNS` | DNS resolver for the Navidrome container (default `1.1.1.1`) |
| `POSTGRES_PASSWORD` | DB password (default: `audiomusepassword`) |
| `AI_MODEL_PROVIDER` | `NONE`, `OLLAMA`, `OPENAI`, `GEMINI`, `MISTRAL` |
| `CLAP_ENABLED` | Audio-embedding clustering, requires AVX2 (default: `true`) |
| `MUSIC_PROXY_AUTH_SECRET` | shared secret between NPM and nginx for Authentik `X-Authentik-*` headers (`X-MUSIC-Proxy-Secret`) |
| `MAX_UPLOAD_BYTES` | Web UI upload limit in bytes (default 2 GB) |
| `YTDLP_COOKIES_HOST_PATH` | Host path to a cookies.txt for YouTube bot checks |
| `AUDIOMUSE_USER` / `AUDIOMUSE_PASSWORD` | AudioMuse-AI basic auth (blank disables) |
| `API_TOKEN` / `JWT_SECRET` | AudioMuse-AI API token / JWT signing key |

`NAVIDROME_URL` is not an `.env` variable: it is set per service in `docker-compose.yml`
(`http://navidrome:4533` for the local stack, the music machine's IP in the external setup).
