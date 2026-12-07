import re as _re
from difflib import SequenceMatcher

from metadata import (
    artist_album_entries,
    deezer_album_info,
    itunes_album_info,
    musicbrainz_album_info,
    popular_album_entries,
    track_info,
)


def _title_slug(stem: str) -> str:
    """Normalise a filename stem to a comparable catalog slug."""
    value = stem.split(" - ", 1)[1] if " - " in stem else stem
    value = _re.sub(r"^\d+[\s.\-]+", "", value)
    return _re.sub(r"[^\w]", "", value.casefold())


def _lastfm_track_name(artist: str, track: str, api_key: str) -> str | None:
    """Return a catalog-corrected track name, or None on failure."""
    info = track_info(artist, track, api_key)
    canonical = info.get("title") or ""
    return canonical if canonical and canonical != track else None


def _lastfm_tracklist(artist: str, album: str, api_key: str) -> dict[str, tuple[int, str]]:
    """Return {title_slug: (rank, original_name)} from a free catalog."""
    tracks = musicbrainz_album_info(artist, album).get("tracks") or []
    if not tracks:
        tracks = deezer_album_info(artist, album).get("tracks") or []
    if not tracks:
        tracks = itunes_album_info(artist, album).get("tracks") or []
    result = {}
    for rank, name in enumerate(tracks, 1):
        if name:
            result[_re.sub(r"[^\w]", "", name.casefold())] = (rank, name)
    return result


def _match_to_tracklist(
    slug: str, tracklist: dict[str, tuple[int, str]]
) -> tuple[int, str] | None:
    """Return (rank, name) for the best track-list match."""
    entry = tracklist.get(slug)
    if entry:
        return entry
    for remote_slug, (rank, name) in tracklist.items():
        if remote_slug and slug and (remote_slug in slug or slug in remote_slug):
            return rank, name
    best_ratio, best_entry = 0.0, None
    for remote_slug, entry in tracklist.items():
        if remote_slug:
            ratio = SequenceMatcher(None, slug, remote_slug).ratio()
            if ratio > best_ratio:
                best_ratio, best_entry = ratio, entry
    return best_entry if best_ratio >= 0.82 else None


def _lastfm_artist_albums(artist: str, api_key: str) -> list[str]:
    return [
        entry["name"]
        for entry in artist_album_entries(artist, api_key, limit=100)
    ]


def _lastfm_artist_popular_albums(
    artist: str, api_key: str, studio_limit: int = 15
) -> tuple[list[str], list[str]]:
    """Return canonical popular studio album and single/EP names."""
    studios, singles = popular_album_entries(artist, api_key, studio_limit)
    return (
        [entry["name"] for entry in studios],
        [entry["name"] for entry in singles],
    )
