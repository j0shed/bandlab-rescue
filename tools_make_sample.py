"""Generate a sample rescued song package for proof and screenshots."""
import math, struct, sys, wave, zipfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bandlab_rescue.core import add_preset_links, build_destination_packages, create_song, ingest_file, make_midi, write_library_index

def make_wav(path, freq):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(44100)
        w.writeframes(b"".join(struct.pack("<h", int(10000 * math.sin(2 * math.pi * freq * i / 44100))) for i in range(44100)))

root = Path(__file__).resolve().parent / "sample"
downloads = root / "Downloads"; library = root / "BandLab Rescue"
for name, freq in [("Drums.wav", 220), ("Bass.wav", 110), ("Vocal.wav", 660), ("Sample Song mixdown.wav", 440)]:
    make_wav(downloads / name, freq)
make_midi(downloads / "Drums.mid", 120); make_midi(downloads / "Vocal.mid", 120, 64)
with zipfile.ZipFile(downloads / "stems.zip", "w") as z:
    z.write(downloads / "Drums.wav", "Drums.wav"); z.write(downloads / "Vocal.wav", "Vocal.wav")
song = create_song(library, "Sample Song")
for name in ["stems.zip", "Bass.wav", "Drums.mid", "Vocal.mid", "Sample Song mixdown.wav"]:
    print(ingest_file(song, downloads / name))
song.tempo_bpm = 120; song.key = "C major"; song.lyrics = "Sample lyric line"
song.sections = [{"bar": "1", "name": "Intro"}, {"bar": "9", "name": "Chorus"}]
song.autopitch = [{"track": "Vocal", "key": "C", "scale": "major", "intensity": "50", "style": "natural"}]
add_preset_links(song, ["https://www.bandlab.com/example-preset-link"])
song.save(); write_library_index(library)
print(song.verify())
print({k: str(v) for k, v in build_destination_packages(song).items()})
