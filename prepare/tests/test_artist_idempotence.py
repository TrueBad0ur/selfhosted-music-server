import contextlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path

from mutagen import File as MutagenFile

from process_file import process_file
from tags import get_tags


class ArtistIdempotenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.album = Path(self.temp.name) / "Initial D" / "Compilation" / "CD1"
        self.album.mkdir(parents=True)

    def tearDown(self):
        self.temp.cleanup()

    def _flac(self) -> Path:
        path = self.album / "01. John Desire - Chemical Love.flac"
        subprocess.run([
            "ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
            "sine=frequency=440:duration=0.05", str(path),
        ], check=True)
        media = MutagenFile(path)
        media["artist"] = ["John Desire"]
        media["albumartist"] = ["Initial D"]
        media["album"] = ["Compilation CD1"]
        media["title"] = ["Chemical Love"]
        media.save()
        return path

    def test_apply_then_preview_is_idempotent_for_multivalue_flac_artist(self):
        path = self._flac()
        process_file(path, True, False, False, True)
        media = MutagenFile(path)
        self.assertEqual(media.get("artist"), ["John Desire", "Initial D"])
        self.assertEqual(get_tags(media)["artist"], "John Desire; Initial D")

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            process_file(path, False, False, False, True)
        self.assertEqual(output.getvalue(), "")

    def test_comma_and_slash_in_artist_name_stay_intact(self):
        for artist in ("Earth, Wind & Fire", "AC/DC"):
            folder = artist.replace("/", "_")
            album = Path(self.temp.name) / folder / "Album"
            album.mkdir(parents=True)
            path = album / f"{folder} - Track.flac"
            subprocess.run([
                "ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                "sine=frequency=440:duration=0.05", str(path),
            ], check=True)
            media = MutagenFile(path)
            media["artist"] = [artist]
            media["albumartist"] = [artist]
            media["album"] = ["Album"]
            media["title"] = ["Track"]
            media.save()

            process_file(path, True, False, True, False)
            self.assertEqual(MutagenFile(path).get("artist"), [artist])
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                process_file(path, False, False, True, False)
            self.assertEqual(output.getvalue(), "")

    def test_existing_native_multivalue_artist_needs_no_fix(self):
        path = self._flac()
        media = MutagenFile(path)
        media["artist"] = ["John Desire", "Initial D"]
        media.save()

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            process_file(path, False, False, True, True)
        self.assertNotIn("multi-artist", output.getvalue())
        self.assertNotIn("artist:", output.getvalue())

    def test_case_only_duplicate_is_removed_and_not_readded_by_albumartist(self):
        album = Path(self.temp.name) / "MERCENARY" / "First Breath"
        album.mkdir(parents=True)
        path = album / "MERCENARY - Watching Me.flac"
        subprocess.run([
            "ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
            "sine=frequency=440:duration=0.05", str(path),
        ], check=True)
        media = MutagenFile(path)
        media["artist"] = ["Mercenary", "MERCENARY"]
        media["albumartist"] = ["MERCENARY"]
        media["album"] = ["First Breath"]
        media["title"] = ["Watching Me"]
        media.save()

        process_file(path, True, False, True, True)
        self.assertEqual(MutagenFile(path).get("artist"), ["Mercenary"])
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            process_file(path, False, False, True, True)
        self.assertEqual(output.getvalue(), "")

    def test_watermark_rename_does_not_overwrite_existing_track(self):
        album = Path(self.temp.name) / "Artist" / "Album"
        album.mkdir(parents=True)
        existing = album / "Artist - Track.flac"
        watermarked = album / "Artist - Track (spam.example).flac"
        subprocess.run([
            "ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
            "sine=frequency=300:duration=0.5", str(existing),
        ], check=True)
        subprocess.run([
            "ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
            "sine=frequency=600:duration=0.05", str(watermarked),
        ], check=True)
        for path in (existing, watermarked):
            media = MutagenFile(path)
            media["artist"] = ["Artist"]
            media["albumartist"] = ["Artist"]
            media["album"] = ["Album"]
            media["title"] = ["Track"]
            media.save()

        process_file(watermarked, True, False, True, True)
        self.assertGreater(existing.stat().st_size, 10_000)
        self.assertTrue(watermarked.exists())

    def test_punctuation_only_artist_fragment_is_dropped_and_stays_dropped(self):
        album = Path(self.temp.name) / "алёна швец" / "первое свидание"
        album.mkdir(parents=True)
        path = album / "алёна швец - первое свидание.flac"
        subprocess.run([
            "ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
            "sine=frequency=440:duration=0.05", str(path),
        ], check=True)
        media = MutagenFile(path)
        # A stylized name ending in a period ("алёна швец.") that got split
        # into ["алёна швец", "."] by an earlier pass - the "." must not be
        # kept as a second artist.
        media["artist"] = ["алёна швец", "."]
        media["albumartist"] = ["алёна швец"]
        media["album"] = ["первое свидание"]
        media["title"] = ["первое свидание"]
        media.save()

        process_file(path, True, False, True, True)
        self.assertEqual(MutagenFile(path).get("artist"), ["алёна швец"])

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            process_file(path, False, False, True, True)
        self.assertEqual(output.getvalue(), "")

    def test_junk_baked_into_a_single_artist_string_is_cleaned(self):
        # The real-world shape of the bug: not a genuine multi-value frame,
        # but ONE stored value that already contains the embedded "; ." -
        # e.g. from get_tags() joining a corrupted multi-value frame back
        # into a single string on an earlier pass.
        album = Path(self.temp.name) / "алёна швец" / "первое свидание"
        album.mkdir(parents=True)
        path = album / "алёна швец - первое свидание.flac"
        subprocess.run([
            "ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
            "sine=frequency=440:duration=0.05", str(path),
        ], check=True)
        media = MutagenFile(path)
        media["artist"] = ["алёна швец; ."]
        media["albumartist"] = ["алёна швец"]
        media["album"] = ["первое свидание"]
        media["title"] = ["первое свидание"]
        media.save()

        process_file(path, True, False, True, True)
        self.assertEqual(MutagenFile(path).get("artist"), ["алёна швец"])

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            process_file(path, False, False, True, True)
        self.assertEqual(output.getvalue(), "")

    def test_album_title_fragments_are_not_kept_as_artists(self):
        album_name = "Work One; Work Two"
        album = Path(self.temp.name) / "Conductor" / album_name
        album.mkdir(parents=True)
        path = album / "Conductor - Movement.flac"
        subprocess.run([
            "ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
            "sine=frequency=440:duration=0.05", str(path),
        ], check=True)
        media = MutagenFile(path)
        media["artist"] = ["Conductor", "Work One", "Work Two"]
        media["albumartist"] = [album_name]
        media["album"] = ["Wrong Nested Folder"]
        media["title"] = ["Movement"]
        media.save()

        process_file(
            path, True, False, True, True,
            library_root=Path(self.temp.name),
        )
        media = MutagenFile(path)
        self.assertEqual(media.get("artist"), ["Conductor"])
        self.assertEqual(media.get("albumartist"), ["Conductor"])
        self.assertEqual(media.get("album"), [album_name])


if __name__ == "__main__":
    unittest.main()
