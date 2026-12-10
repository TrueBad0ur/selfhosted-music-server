import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import metadata
from checks import strip_watermarks
from common import is_excluded


class MetadataTests(unittest.TestCase):
    def test_artist_search_merges_deezer_and_musicbrainz(self):
        deezer = [{
            "name": "Artist", "nb_fan": 123, "picture_medium": "deezer-cover",
        }]
        musicbrainz = [
            {"id": "artist-id", "name": "Artist", "score": 100},
            {"id": "other-id", "name": "Other Artist", "score": 91},
        ]
        with patch("metadata._deezer_artist_search", return_value=deezer), \
             patch("metadata._musicbrainz_artist_search", return_value=musicbrainz):
            artists = metadata.artist_search("Artist", limit=10)
        self.assertEqual([item["name"] for item in artists], ["Artist", "Other Artist"])
        self.assertEqual(artists[0]["listeners"], 123)
        self.assertEqual(artists[0]["image"][0]["#text"], "deezer-cover")

    def test_artist_album_entries_merge_deezer_rank_with_musicbrainz_fallback(self):
        deezer = [{
            "title": "Popular Album", "fans": 500, "cover_medium": "deezer-cover",
            "record_type": "album", "release_date": "2020-01-02",
        }]
        musicbrainz = [
            {
                "id": "popular-id", "title": "Popular Album", "primary-type": "Album",
                "first-release-date": "2020", "secondary-types": [],
            },
            {
                "id": "missing-id", "title": "Missing EP", "primary-type": "EP",
                "first-release-date": "2021", "secondary-types": [],
            },
        ]
        with patch("metadata._deezer_artist_albums", return_value=deezer), \
             patch("metadata._musicbrainz_artist_release_groups", return_value=musicbrainz):
            albums = metadata.artist_album_entries("Artist")
        self.assertEqual([item["name"] for item in albums], ["Popular Album", "Missing EP"])
        self.assertEqual(albums[0]["playcount"], 500)
        self.assertEqual(albums[1]["type"], "EP")
        self.assertIn("release-group/missing-id/front-250", albums[1]["images"][0]["#text"])

    def test_slug_and_transliteration_match(self):
        self.assertEqual(metadata.slug("2020 - Hello, World!"), "helloworld")
        variants = metadata.title_variants("На чёрный день")
        self.assertIn("nachyornyyden", variants)
        self.assertIn("nachyornyjden", variants)
        self.assertIn("nachyornyiden", variants)

    def test_title_variants_ignore_known_media_and_credit_suffixes(self):
        expected = metadata.slug("Come Dream With Me")
        self.assertIn(expected, metadata.title_variants("Come Dream With Me (Official Track)"))
        paradise = metadata.slug("Gangsta's Paradise")
        self.assertNotIn(paradise, metadata.title_variants("Gangsta's Paradise (feat. L.V.)"))
        self.assertIn(paradise, metadata.relaxed_title_variants("Gangsta's Paradise (feat. L.V.)"))

    def test_title_variants_match_abbreviation_expansion_and_karaoke_mix(self):
        self.assertTrue(
            metadata.title_variants("ЧП (Четверо парней)")
            & metadata.title_variants("Четверо парней")
        )
        self.assertTrue(
            metadata.title_variants("Если хочешь остаться (караоке микс)")
            & metadata.title_variants("Если хочешь остаться (караоке)")
        )

    def test_feature_credit_is_not_mistaken_for_domain_watermark(self):
        self.assertEqual(
            strip_watermarks("Hodokete,Ambivalence (feat.ACCAMER)"),
            "Hodokete,Ambivalence (feat.ACCAMER)",
        )
        self.assertEqual(strip_watermarks("Track (spam.example)"), "Track")

    def test_find_named_dir_handles_year_and_case(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            expected = root / "Artist"
            expected.mkdir()
            self.assertEqual(metadata.find_named_dir(root, "artist"), expected)

    def test_find_named_dir_rejects_absolute_and_parent_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "music"
            root.mkdir()
            outside = Path(temp) / "outside"
            outside.mkdir()
            self.assertIsNone(metadata.find_named_dir(root, str(outside)))
            self.assertIsNone(metadata.find_named_dir(root, ".."))
            self.assertIsNone(metadata.find_named_dir(root, "../outside"))

    def test_popular_filter_is_shared_and_deterministic(self):
        entries = [
            {"name": "Studio One", "playcount": 10000, "images": []},
            {"name": "Small", "playcount": 499, "images": []},
            {"name": "Live in Town", "playcount": 9000, "images": []},
            {"name": "Song - Single", "playcount": 1000, "images": []},
        ]
        with patch("metadata.artist_album_entries", return_value=entries):
            studios, singles = metadata.popular_album_entries("Artist")
        self.assertEqual([item["name"] for item in studios], ["Studio One"])
        self.assertEqual([item["name"] for item in singles], ["Song - Single"])

    def test_album_info_uses_musicbrainz(self):
        with patch("metadata.musicbrainz_album_info", return_value={
                 "tracks": ["One", "Two"], "durations": [60, 70],
                 "artists": [["X"], ["X"]], "year": "2020",
                 "cover_url": "cover", "name": "A", "artist": "X",
             }):
            info = metadata.album_info("X", "A")
        self.assertEqual(info["tracks"], ["One", "Two"])
        self.assertEqual(info["year"], "2020")
        self.assertEqual(info["track_source"], "musicbrainz")

    def test_track_info_uses_catalog_resolver(self):
        resolved = {"title": "Canonical", "artists": ["Artist"], "album": "Album"}
        with patch("metadata.resolve_track_metadata", return_value=resolved):
            info = metadata.track_info("Artist", "Track")
        self.assertEqual(info, {"title": "Canonical", "artist": "Artist", "album": "Album"})

    def test_musicbrainz_uses_earliest_release_year_when_detail_falls_back(self):
        search = {
            "releases": [
                {
                    "id": "original", "title": "Album", "date": "2006",
                    "artist-credit": [{"name": "Artist"}],
                },
                {
                    "id": "reissue", "title": "Album", "date": "2016-08-05",
                    "artist-credit": [{"name": "Artist"}],
                },
            ],
        }
        reissue = {
            "media": [{"tracks": [{"position": 1, "title": "Track", "length": 60000}]}],
        }
        with patch("metadata._json_request", side_effect=[search, {}, reissue]), \
             patch("metadata.time.sleep"):
            info = metadata.musicbrainz_album_info("Artist", "Album")
        self.assertEqual(info["tracks"], ["Track"])
        self.assertEqual(info["year"], "2006")

    def test_deezer_album_follows_all_track_pages(self):
        search = {"data": [{"id": 42, "title": "Album", "artist": {"name": "Artist"}}]}
        detail = {
            "release_date": "2021-01-01", "cover_xl": "cover", "nb_tracks": 2,
            "tracks": {
                "data": [{"id": 1, "title": "One", "duration": 60, "disk_number": 1, "track_position": 1}],
            },
        }
        page_two = {
            "data": [
                {"id": 1, "title": "One", "duration": 60, "disk_number": 1, "track_position": 1},
                {"id": 2, "title": "Two", "duration": 70, "disk_number": 1, "track_position": 2},
            ],
        }
        with patch("metadata._json_request", side_effect=[search, detail, page_two]):
            info = metadata.deezer_album_info("Artist", "Album")
        self.assertEqual(info["tracks"], ["One", "Two"])
        self.assertEqual(info["durations"], [60.0, 70.0])

    def test_deezer_album_retries_with_simple_search(self):
        advanced_empty = {"data": []}
        simple_search = {
            "data": [{"id": 42, "title": "Album", "artist": {"name": "Artist"}}],
        }
        detail = {
            "release_date": "2020-01-01",
            "tracks": {"data": [{"title": "Track", "duration": 60}]},
        }
        with patch(
            "metadata._json_request", side_effect=[advanced_empty, simple_search, detail]
        ) as request:
            info = metadata.deezer_album_info("Artist", "Album")
        self.assertEqual(info["tracks"], ["Track"])
        self.assertIn("Artist+Album", request.call_args_list[1].args[0])

    def test_deezer_album_accepts_alias_confirmed_by_track_credit(self):
        search = {
            "data": [
                {"id": 42, "title": "Rastafaray", "artist": {"name": "Артем Тото"}},
            ],
        }
        detail = {
            "release_date": "2017-11-21",
            "nb_tracks": 2,
            "tracks": {
                "data": [
                    {"title": "Urban", "artist": {"name": "Артем Тото"}, "duration": 188},
                    {"title": "Rastafaray", "artist": {"name": "Тото"}, "duration": 289},
                ],
            },
        }
        with patch("metadata._json_request", side_effect=[search, detail]):
            info = metadata.deezer_album_info("Тото", "Rastafaray")
        self.assertEqual(info["tracks"], ["Urban", "Rastafaray"])

    def test_deezer_album_rejects_unrelated_same_title_artist(self):
        search = {
            "data": [
                {"id": 42, "title": "Album", "artist": {"name": "Unrelated Artist"}},
            ],
        }
        detail = {
            "tracks": {
                "data": [
                    {"title": "Track", "artist": {"name": "Unrelated Artist"}},
                ],
            },
        }
        with patch("metadata._json_request", side_effect=[search, detail]):
            info = metadata.deezer_album_info("Artist", "Album")
        self.assertEqual(info["tracks"], [])

    def test_tracklist_similarity_accepts_seventy_percent_ordered_subset(self):
        short = ["Three", "Four", "Five", "Six", "Eight", "Nine", "Ten"]
        complete = ["One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten"]
        self.assertEqual(metadata._tracklist_similarity(short, complete), 0.7)
        self.assertEqual(metadata._tracklist_similarity(list(reversed(short)), complete), 0.0)

    def test_verified_album_requires_catalog_consensus(self):
        base = {
            "artist": "Artist", "name": "Album", "year": "2020",
            "tracks": ["One", "Two"], "cover_url": "", "error": None,
            "catalogs": {"deezer": ["One", "Two"], "musicbrainz": ["One", "Two", "Three"]},
            "catalog_durations": {"deezer": [], "musicbrainz": [60, 70, 80]},
        }
        itunes = {"tracks": ["One", "Two"], "durations": [61, 71], "year": "2019", "cover_url": "itunes-cover"}
        deezer = {"tracks": ["One", "Two"], "durations": [61, 71], "year": "", "cover_url": ""}
        empty = {"tracks": [], "durations": [], "artists": [], "year": "", "cover_url": ""}
        with patch("metadata.album_info", return_value=base), \
             patch("metadata.itunes_album_info", return_value=itunes), \
             patch("metadata.deezer_album_info", return_value=deezer), \
             patch("metadata.fourwords_album_info", return_value=empty):
            info = metadata.verified_album_info("Artist", "Album")
        self.assertEqual(info["tracks"], ["One", "Two"])
        self.assertEqual(info["verified_by"], ["deezer", "itunes"])
        self.assertEqual(info["year"], "2019")
        self.assertEqual(info["cover_url"], "itunes-cover")
        self.assertEqual(info["track_durations"], [61, 71])

    def test_verified_album_allows_one_exact_catalog(self):
        tracks = ["One", "Two", "Three"]
        base = {
            "artist": "Artist", "name": "Album", "year": "2020",
            "tracks": tracks, "cover_url": "cover", "error": None,
            "catalogs": {"musicbrainz": tracks},
            "catalog_durations": {"musicbrainz": []},
            "catalog_artists": {"musicbrainz": [["Artist"]] * 3},
        }
        empty = {
            "tracks": [], "durations": [], "artists": [],
            "year": "", "cover_url": "",
        }
        with patch("metadata.album_info", return_value=base),              patch("metadata.itunes_album_info", return_value=empty),              patch("metadata.deezer_album_info", return_value=empty),              patch("metadata.fourwords_album_info", return_value=empty):
            info = metadata.verified_album_info("Artist", "Album")
        self.assertEqual(info["tracks"], tracks)
        self.assertEqual(info["verified_by"], ["musicbrainz"])
        self.assertTrue(info["single_source"])
        self.assertIsNone(info["error"])

    def test_verified_album_reports_conflicting_catalogs(self):
        base = {
            "artist": "Artist", "name": "Album", "year": "",
            "tracks": ["One", "Two"], "cover_url": "", "error": None,
            "catalogs": {"deezer": ["One", "Two"], "musicbrainz": ["Other"]},
            "catalog_durations": {"deezer": [], "musicbrainz": [60]},
        }
        itunes = {"tracks": ["Different", "Edition", "Here"], "durations": [1, 2, 3], "year": "", "cover_url": ""}
        deezer = {"tracks": ["Third", "Fourth", "Fifth"], "durations": [1, 2, 3], "year": "", "cover_url": ""}
        empty = {"tracks": [], "durations": [], "artists": [], "year": "", "cover_url": ""}
        with patch("metadata.album_info", return_value=base), \
             patch("metadata.itunes_album_info", return_value=itunes), \
             patch("metadata.deezer_album_info", return_value=deezer), \
             patch("metadata.fourwords_album_info", return_value=empty):
            info = metadata.verified_album_info("Artist", "Album")
        self.assertEqual(info["tracks"], [])
        self.assertTrue(info["selection_required"])
        self.assertEqual(
            set(info["catalog_choices"]),
            {"deezer", "musicbrainz", "itunes"},
        )

        with patch("metadata.album_info", return_value=base),              patch("metadata.itunes_album_info", return_value=itunes),              patch("metadata.deezer_album_info", return_value=deezer),              patch("metadata.fourwords_album_info", return_value=deezer):
            selected = metadata.verified_album_info(
                "Artist", "Album", preferred_source="itunes",
            )
        self.assertEqual(selected["tracks"], itunes["tracks"])
        self.assertEqual(selected["selected_source"], "itunes")
        self.assertTrue(selected["selected_by_user"])
        self.assertFalse(selected["selection_required"])

    def test_verified_album_allows_catalogs_to_omit_feature_credits(self):
        base = {
            "artist": "Auram", "name": "Lost Time", "year": "",
            "tracks": ["Burn (feat. Wrenn)", "Find You", "Lost Time (feat. Beau Young Prince)"],
            "cover_url": "", "error": None,
            "catalogs": {
                "musicbrainz": ["Burn (feat. Wrenn)", "Find You", "Lost Time (feat. Beau Young Prince)"],
            },
            "catalog_durations": {"musicbrainz": []},
        }
        itunes = {"tracks": [], "durations": [], "year": "", "cover_url": ""}
        deezer = {
            "tracks": ["Burn", "Find You", "Lost Time"],
            "durations": [224, 208, 200], "year": "2016", "cover_url": "cover",
        }
        with patch("metadata.album_info", return_value=base), \
             patch("metadata.itunes_album_info", return_value=itunes), \
             patch("metadata.deezer_album_info", return_value=deezer), \
             patch("metadata.fourwords_album_info", return_value=itunes):
            info = metadata.verified_album_info("Auram", "Lost Time")
        self.assertEqual(info["verified_by"], ["deezer", "musicbrainz"])
        self.assertEqual(info["tracks"], base["tracks"])
        self.assertEqual(info["track_durations"], [224, 208, 200])

    def test_fourwords_album_info_parses_exact_album(self):
        search = """
        <a href='https://www.4words.ru/album/5632'>
          <div class='viewSearch__title'><p>Иголка</p></div>
          <div class='viewSearch__subtitle'><p>Виктория Дайнеко &bull; 2008</p></div>
        </a>
        """
        detail = """
        <meta property="og:title" content="Виктория Дайнеко — Иголка (альбом)" />
        <meta property="og:image" content="https://example.test/cover.jpg" />
        <div>дата выпуска:</div><div class="albumHeader-info__right"><p>6 Марта 2008</p></div>
        <div class="tracklist__position"><p>1</p></div>
        <div class="tracklist__songTitle"><p><a href="#">Иголка</a></p></div>
        <div class="tracklist__duration"><p>03:43</p></div>
        <div class="tracklist__position"><p>2</p></div>
        <div class="tracklist__songTitle"><p>Что теряю я</p></div>
        <div class="tracklist__duration"><p>03:12</p></div>
        """
        with patch("metadata._text_request", side_effect=[search, detail]):
            info = metadata.fourwords_album_info("Виктория Дайнеко", "Иголка")
        self.assertEqual(info["tracks"], ["Иголка", "Что теряю я"])
        self.assertEqual(info["durations"], [223, 192])
        self.assertEqual(info["year"], "2008")

    def test_verified_album_uses_fourwords_as_independent_catalog(self):
        tracks = ["Иголка", "Что теряю я"]
        base = {
            "artist": "Виктория Дайнеко", "name": "Иголка", "year": "",
            "tracks": tracks, "cover_url": "", "error": None,
            "catalogs": {"musicbrainz": tracks},
            "catalog_durations": {"musicbrainz": []},
        }
        empty = {"tracks": [], "durations": [], "year": "", "cover_url": ""}
        fourwords = {
            "tracks": tracks, "durations": [223, 192], "year": "2008", "cover_url": "cover",
        }
        with patch("metadata.album_info", return_value=base), \
             patch("metadata.itunes_album_info", return_value=empty), \
             patch("metadata.deezer_album_info", return_value=empty), \
             patch("metadata.fourwords_album_info", return_value=fourwords):
            info = metadata.verified_album_info("Виктория Дайнеко", "Иголка")
        self.assertEqual(info["verified_by"], ["musicbrainz", "fourwords"])
        self.assertEqual(info["year"], "2008")
        self.assertEqual(info["track_durations"], [223, 192])

    def test_verified_album_prefers_one_track_supersequence(self):
        short = ["One", "Two", "Four"]
        complete = ["One", "Two", "Inserted", "Four"]
        base = {
            "artist": "Artist", "name": "Album", "year": "2006",
            "tracks": short, "cover_url": "", "error": None,
            "catalogs": {"deezer": short, "musicbrainz": complete},
            "catalog_durations": {
                "deezer": [], "musicbrainz": [60, 70, 80, 90],
            },
        }
        empty = {"tracks": [], "durations": [], "year": "", "cover_url": ""}
        deezer_mock = {"tracks": short, "durations": [], "year": "", "cover_url": ""}
        with patch("metadata.album_info", return_value=base), \
             patch("metadata.itunes_album_info", return_value=empty), \
             patch("metadata.deezer_album_info", return_value=deezer_mock), \
             patch("metadata.fourwords_album_info", return_value=empty):
            info = metadata.verified_album_info("Artist", "Album")
        self.assertEqual(info["verified_by"], ["deezer", "musicbrainz"])
        self.assertEqual(info["tracks"], complete)
        self.assertEqual(info["track_durations"], [60, 70, 80, 90])

    def test_verified_album_keeps_per_track_artist_credits(self):
        tracks = ["Solo", "Collaboration"]
        base = {
            "artist": "Alpha", "name": "Album", "year": "2024",
            "tracks": tracks, "cover_url": "", "error": None,
            "catalogs": {"deezer": tracks, "musicbrainz": tracks},
            "catalog_durations": {"deezer": [], "musicbrainz": [60, 70]},
            "catalog_artists": {
                "deezer": [["Alpha"], ["Alpha"]],
                "musicbrainz": [["Alpha"], ["Alpha", "Beta"]],
            },
        }
        empty = {"tracks": [], "durations": [], "artists": [], "year": "", "cover_url": ""}
        with patch("metadata.album_info", return_value=base), \
             patch("metadata.itunes_album_info", return_value=empty), \
             patch("metadata.deezer_album_info", return_value=empty), \
             patch("metadata.fourwords_album_info", return_value=empty):
            info = metadata.verified_album_info("Alpha", "Album")
        self.assertEqual(info["track_artists"], [["Alpha"], ["Alpha", "Beta"]])

    def test_track_metadata_requires_two_catalogs_and_merges_artists(self):
        itunes = [{
            "source": "itunes", "title": "IVL", "artists": ["MACAN", "SCIRENA"],
            "album": "IVL", "duration": 200, "cover_url": "cover", "year": "2023",
        }]
        deezer = [{
            "source": "deezer", "title": "IVL", "artists": ["MACAN"],
            "album": "IVL", "duration": 200, "cover_url": "", "year": "",
        }]
        with patch("metadata._itunes_track_candidates", return_value=itunes), \
             patch("metadata._deezer_track_candidates", return_value=deezer), \
             patch("metadata._musicbrainz_track_candidates", return_value=[]):
            info = metadata.resolve_track_metadata(["MACAN"], "IVL", 200)
        self.assertEqual(info["artists"], ["MACAN", "SCIRENA"])
        self.assertEqual(info["album"], "IVL")
        self.assertEqual(info["verified_by"], ["itunes", "deezer"])

    def test_bypass_and_hidden_directories_are_excluded(self):
        self.assertTrue(is_excluded(Path("/music/All/All")))
        self.assertTrue(is_excluded(Path("/music/Artist/Album/.download-123")))
        self.assertFalse(is_excluded(Path("/music/Artist/Album")))



if __name__ == "__main__":
    unittest.main()
