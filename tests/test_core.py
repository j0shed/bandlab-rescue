import json, math, struct, sys, tempfile, unittest, wave, zipfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bandlab_rescue.core import (DownloadsWatcher, add_preset_links,
    build_destination_packages, create_song, ingest_file, make_midi)

def make_wav(path, seconds=1.0, freq=440):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(44100)
        frames = b"".join(struct.pack("<h", int(12000 * math.sin(2 * math.pi * freq * i / 44100)))
                           for i in range(int(seconds * 44100)))
        w.writeframes(frames)

class RescueTest(unittest.TestCase):
    def test_sample_song_end_to_end(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td); downloads = td / "Downloads"; downloads.mkdir()
            make_wav(downloads / "Drums.wav", freq=220)
            make_wav(downloads / "Vocal.wav", freq=660)
            make_wav(downloads / "Sample Song mixdown.wav", freq=440)
            make_midi(downloads / "Drums.mid", bpm=120)
            make_midi(downloads / "Vocal.mid", bpm=120, note=64)
            stems_zip = downloads / "stems.zip"
            with zipfile.ZipFile(stems_zip, "w") as z:
                z.write(downloads / "Drums.wav", "Drums.wav")
                z.write(downloads / "Vocal.wav", "Vocal.wav")
            watcher = DownloadsWatcher(downloads)
            make_wav(downloads / "Bass.wav", freq=110)
            self.assertEqual([p.name for p in watcher.poll()], ["Bass.wav"])

            song = create_song(td / "library", "Sample Song")
            ingest_file(song, stems_zip)
            ingest_file(song, downloads / "Bass.wav")
            ingest_file(song, downloads / "Drums.mid")
            ingest_file(song, downloads / "Vocal.mid")
            ingest_file(song, downloads / "Sample Song mixdown.wav")
            song.tempo_bpm = 120; song.key = "C major"; song.lyrics = "Sample lyric"
            song.sections = [{"bar": "1", "name": "Intro"}, {"bar": "9", "name": "Chorus"}]
            song.autopitch = [{"track": "Vocal", "key": "C", "scale": "major", "intensity": "50", "style": "natural"}]
            add_preset_links(song, ["https://www.bandlab.com/example-preset"])
            song.save()
            data = json.loads((song.root / "song.json").read_text())
            self.assertEqual(data["tempo_bpm"], 120)
            report = song.verify()
            self.assertTrue(report["ok"], report)
            self.assertEqual(report["stem_count"], 3)
            self.assertEqual(report["score_percent"], 100)
            packages = build_destination_packages(song)
            self.assertEqual(set(packages), {"tunio", "soundtrap", "lalaland", "daw", "universal"})
            for path in packages.values():
                self.assertTrue(path.exists() and path.stat().st_size > 0, path)
                with zipfile.ZipFile(path) as z:
                    self.assertIsNone(z.testzip())
            with zipfile.ZipFile(packages["tunio"]) as z:
                names = z.namelist()
                self.assertIn("Drums.wav", names); self.assertIn("midi/Drums.mid", names)
                self.assertIn("preset-links.txt", names); self.assertIn("notes.txt", names)
            with zipfile.ZipFile(packages["daw"]) as z:
                self.assertTrue(any(n.endswith(".dawproject") for n in z.namelist()))

if __name__ == "__main__":
    unittest.main()
