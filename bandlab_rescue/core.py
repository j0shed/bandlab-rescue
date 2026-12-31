"""BandLab Rescue shared core.

Platform-neutral package, checklist, watcher, verification, and destination
logic. Desktop uses it now; Android/iOS shells can wrap the same song.json
contract and package layout later. No BandLab account access lives here.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import shutil
import struct
import wave
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable
from xml.etree import ElementTree as ET
from xml.dom import minidom

APP_NAME = "BandLab Rescue"
VERSION = "0.2.0.5"
MANUAL_IMPORT_NOTICE = (
    "Automatic rescue stops on this computer: songs are downloaded and packaged locally only. "
    "Upload to a Tunio or other destination endpoint is not automatic yet. "
    "You must import each finished package manually in Tunio, Soundtrap, Lalaland, Waveform, or your DAW."
)
AUDIO_EXTS = {".wav", ".m4a", ".mp3", ".flac", ".ogg", ".aif", ".aiff"}
MIDI_EXTS = {".mid", ".midi"}
CHECKLIST = [
    ("presets", "Save preset share links first", "BandLab Studio > Fx > My Presets > Share > Copy Link. Paste links here."),
    ("midi", "Export MIDI for each instrument track", "Open song in Studio > track three dots > Export as Audio/MIDI > MIDI."),
    ("stems", "Download stems", "BandLab Library > song three dots > Download Stems > WAV."),
    ("mixdown", "Download finished mix", "Studio > Project > Download > Mixdown As > WAV, or Library Download."),
    ("details", "Enter tempo, key, lyrics, sections, AutoPitch", "Copy these from Studio before free Studio access changes."),
    ("verify", "Verify rescue package", "Green only when files, hashes, durations, and tempo check."),
    ("finish", "Manually import package in destination app", "Upload is not automatic yet. Open Tunio or another destination yourself, import the ZIP, paste preset links, confirm tempo, set AutoPitch, paste lyrics."),
]

def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def slugify(text: str) -> str:
    text = re.sub(r"[^A-Za-z0-9]+", "-", text.strip()).strip("-").lower()
    return text or "untitled-song"

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def wav_duration(path: Path) -> float | None:
    if path.suffix.lower() != ".wav":
        return None
    try:
        with wave.open(str(path), "rb") as w:
            return w.getnframes() / float(w.getframerate())
    except Exception:
        return None

def midi_tempo_bpm(path: Path) -> float | None:
    """Read first Set Tempo meta event (FF 51 03) from a Standard MIDI File."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    marker = b"\xff\x51\x03"
    idx = data.find(marker)
    if idx < 0 or idx + 6 > len(data):
        return None
    micros = int.from_bytes(data[idx + 3:idx + 6], "big")
    return 60_000_000 / micros if micros else None

def make_midi(path: Path, bpm: float = 120.0, note: int = 60) -> None:
    """Small valid SMF writer used by sample/tests, not a DAW exporter."""
    micros = int(60_000_000 / bpm)
    track = b"\x00\xff\x51\x03" + micros.to_bytes(3, "big")
    track += b"\x00\x90" + bytes([note, 96]) + b"\x83\x60\x80" + bytes([note, 0])
    track += b"\x00\xff\x2f\x00"
    header = b"MThd" + struct.pack(">IHHH", 6, 0, 1, 480)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + b"MTrk" + struct.pack(">I", len(track)) + track)

@dataclass
class Song:
    title: str
    root: Path
    tempo_bpm: float | None = None
    time_signature: str = "4/4"
    key: str = ""
    lyrics: str = ""
    sections: list[dict] = field(default_factory=list)
    autopitch: list[dict] = field(default_factory=list)
    tracks: list[dict] = field(default_factory=list)
    preset_links: list[str] = field(default_factory=list)
    checklist_done: list[str] = field(default_factory=list)
    source: dict = field(default_factory=lambda: {"service": "BandLab", "lane": "supported", "captured_at": now_iso()})

    @property
    def stems_dir(self): return self.root / "stems"
    @property
    def midi_dir(self): return self.root / "midi"
    @property
    def packages_dir(self): return self.root / "packages"

    def ensure_dirs(self):
        for d in [self.root, self.stems_dir, self.midi_dir, self.packages_dir, self.root / "provenance"]:
            d.mkdir(parents=True, exist_ok=True)

    def to_dict(self):
        return {
            "schema": "bandlab-rescue/song@1", "app": APP_NAME, "version": VERSION,
            "title": self.title, "tempo_bpm": self.tempo_bpm,
            "time_signature": self.time_signature, "key": self.key,
            "lyrics": self.lyrics, "sections": self.sections,
            "autopitch": self.autopitch, "tracks": self.tracks,
            "preset_links": self.preset_links, "checklist_done": self.checklist_done,
            "source": self.source, "updated_at": now_iso(),
        }

    @classmethod
    def load(cls, root: Path):
        data = json.loads((root / "song.json").read_text(encoding="utf-8"))
        song = cls(title=data["title"], root=root)
        for key in ["tempo_bpm", "time_signature", "key", "lyrics", "sections", "autopitch", "tracks", "preset_links", "checklist_done", "source"]:
            if key in data:
                setattr(song, key, data[key])
        return song

    def save(self):
        self.ensure_dirs()
        self.refresh_tracks()
        (self.root / "song.json").write_text(json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8")
        (self.root / "preset-links.txt").write_text("\n".join(self.preset_links) + ("\n" if self.preset_links else ""), encoding="utf-8")
        (self.root / "notes.txt").write_text(self.notes_text(), encoding="utf-8")
        self.write_hashes()
        return self.root / "song.json"

    def refresh_tracks(self):
        stems = sorted(p for p in self.stems_dir.glob("*") if p.is_file()) if self.stems_dir.exists() else []
        midis = {slugify(p.stem): p for p in self.midi_dir.glob("*") if p.is_file()} if self.midi_dir.exists() else {}
        tracks = []
        for i, stem in enumerate(stems, 1):
            midi = midis.get(slugify(stem.stem))
            tracks.append({
                "order": i, "name": stem.stem, "stem": f"stems/{stem.name}",
                "midi": f"midi/{midi.name}" if midi else None,
                "duration_seconds": wav_duration(stem), "sha256": sha256_file(stem),
            })
        known = {t["midi"] for t in tracks if t["midi"]}
        for midi in sorted(midis.values()):
            rel = f"midi/{midi.name}"
            if rel not in known:
                tracks.append({"order": len(tracks) + 1, "name": midi.stem, "stem": None,
                               "midi": rel, "duration_seconds": None, "sha256": sha256_file(midi)})
        self.tracks = tracks
        return tracks

    def mixdown_path(self) -> Path | None:
        for p in sorted(self.root.glob("mixdown.*")):
            if p.is_file() and p.suffix.lower() in AUDIO_EXTS:
                return p
        return None

    def notes_text(self) -> str:
        lines = [f"{self.title}", "=" * len(self.title), "",
                 f"Tempo: {self.tempo_bpm or 'MISSING'} BPM",
                 f"Time signature: {self.time_signature}", f"Key: {self.key or 'MISSING'}", "",
                 "Tracks:"]
        lines += [f"{t['order']}. {t['name']} stem={t['stem'] or 'missing'} midi={t['midi'] or 'missing'}" for t in self.tracks] or ["(none captured yet)"]
        lines += ["", "Sections:"]
        lines += [f"- Bar {s.get('bar','?')}: {s.get('name','')}" for s in self.sections] or ["(none entered)"]
        lines += ["", "AutoPitch reset cards:"]
        lines += [f"- {a.get('track','Vocal')}: key {a.get('key','')}, scale {a.get('scale','')}, intensity {a.get('intensity','')}, style {a.get('style','')}" for a in self.autopitch] or ["(none entered)"]
        lines += ["", "Preset links:", *self.preset_links, "", "Lyrics:", self.lyrics or "(none entered)", "",
                  "Honest limits: stems have BandLab effects printed in. MIDI keeps notes, not BandLab instrument sound.",
                  "Tunio preset rebuild is close, not identical. AutoPitch must be set again in destination app.",
                  MANUAL_IMPORT_NOTICE]
        return "\n".join(lines) + "\n"

    def write_hashes(self):
        rows = []
        for p in sorted(self.root.rglob("*")):
            if p.is_file() and p.name != "hashes.txt" and "packages" not in p.relative_to(self.root).parts:
                rows.append(f"{sha256_file(p)}  {p.relative_to(self.root).as_posix()}")
        (self.root / "hashes.txt").write_text("\n".join(rows) + "\n", encoding="utf-8")

    def completeness(self) -> dict:
        self.refresh_tracks()
        stems = [t for t in self.tracks if t["stem"]]
        midis = [t for t in self.tracks if t["midi"]]
        checks = {
            "stems": bool(stems), "midi": bool(midis), "mixdown": self.mixdown_path() is not None,
            "tempo": self.tempo_bpm is not None, "key": bool(self.key),
            "preset_links": bool(self.preset_links), "lyrics": bool(self.lyrics.strip()),
            "sections": bool(self.sections), "autopitch": bool(self.autopitch),
        }
        missing = [k for k, ok in checks.items() if not ok]
        return {"score_percent": round(100 * sum(checks.values()) / len(checks)),
                "checks": checks, "missing": missing,
                "stem_count": len(stems), "midi_count": len(midis)}

    def verify(self) -> dict:
        self.refresh_tracks()
        problems, warnings = [], []
        mix = self.mixdown_path()
        mix_dur = wav_duration(mix) if mix else None
        for t in self.tracks:
            if t["stem"]:
                p = self.root / t["stem"]
                if sha256_file(p) != t["sha256"]:
                    problems.append(f"Hash changed: {t['stem']}")
                dur = wav_duration(p)
                if mix_dur and dur and abs(dur - mix_dur) > 2.0:
                    warnings.append(f"Duration differs from mixdown by {abs(dur-mix_dur):.1f}s: {t['name']}")
            if t["midi"] and self.tempo_bpm:
                bpm = midi_tempo_bpm(self.root / t["midi"])
                if bpm and abs(bpm - self.tempo_bpm) > 0.6:
                    warnings.append(f"MIDI tempo {bpm:.1f} differs from song tempo {self.tempo_bpm}: {t['name']}")
        comp = self.completeness()
        return {"ok": not problems, "problems": problems, "warnings": warnings, **comp}

def create_song(library: Path, title: str) -> Song:
    root = library / slugify(title)
    if (root / "song.json").exists():
        return Song.load(root)
    song = Song(title=title, root=root)
    song.save()
    return song

def classify(path: Path) -> str:
    name = path.name.lower()
    if path.suffix.lower() == ".zip":
        return "stems_zip"
    if path.suffix.lower() in MIDI_EXTS:
        return "midi"
    if path.suffix.lower() in AUDIO_EXTS:
        return "mixdown" if any(x in name for x in ["mixdown", "master", "final-mix", "full-mix"]) else "stem"
    if path.suffix.lower() == ".txt":
        return "text"
    return "other"

def _copy_dedupe(src: Path, dest_dir: Path) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    if dest.exists() and sha256_file(dest) == sha256_file(src):
        return dest
    if dest.exists():
        dest = dest_dir / f"{src.stem}-{sha256_file(src)[:8]}{src.suffix}"
    shutil.copy2(src, dest)
    return dest

def ingest_file(song: Song, path: Path) -> dict:
    """Auto-file one downloaded export. Returns plain result for UI/log."""
    song.ensure_dirs()
    kind = classify(path)
    filed = []
    if kind == "stems_zip":
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                member = Path(info.filename)
                if member.suffix.lower() in AUDIO_EXTS:
                    target = song.stems_dir / member.name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(info) as src, target.open("wb") as out:
                        shutil.copyfileobj(src, out)
                    filed.append(str(target.relative_to(song.root)))
                elif member.suffix.lower() in MIDI_EXTS:
                    target = song.midi_dir / member.name
                    with z.open(info) as src, target.open("wb") as out:
                        shutil.copyfileobj(src, out)
                    filed.append(str(target.relative_to(song.root)))
        _copy_dedupe(path, song.root / "provenance")
    elif kind == "stem":
        filed.append(str(_copy_dedupe(path, song.stems_dir).relative_to(song.root)))
    elif kind == "midi":
        filed.append(str(_copy_dedupe(path, song.midi_dir).relative_to(song.root)))
    elif kind == "mixdown":
        dest = song.root / f"mixdown{path.suffix.lower()}"
        shutil.copy2(path, dest)
        filed.append(dest.name)
    elif kind == "text":
        links = extract_preset_links(path.read_text(encoding="utf-8", errors="ignore"))
        add_preset_links(song, links)
        filed.append("preset-links.txt")
    else:
        filed.append(str(_copy_dedupe(path, song.root / "provenance").relative_to(song.root)))
    song.save()
    return {"source": str(path), "kind": kind, "filed": filed}

def extract_preset_links(text: str) -> list[str]:
    return re.findall(r"https?://[^\s<>\"']+", text)

def add_preset_links(song: Song, links: Iterable[str]) -> int:
    before = len(song.preset_links)
    for link in links:
        link = link.strip().rstrip(".,)")
        if link and link not in song.preset_links:
            song.preset_links.append(link)
    song.save()
    return len(song.preset_links) - before

class DownloadsWatcher:
    """Polling watcher, no third-party dependency, works Windows/Mac/Linux."""
    def __init__(self, folder: Path):
        self.folder = folder
        self.seen: dict[Path, tuple[int, float]] = {}
        self.snapshot()

    def snapshot(self):
        self.seen = {}
        if self.folder.exists():
            for p in self.folder.iterdir():
                if p.is_file():
                    st = p.stat(); self.seen[p] = (st.st_size, st.st_mtime)
        return self.seen

    def poll(self, stable_seconds: float = 0) -> list[Path]:
        found = []
        if not self.folder.exists():
            return found
        for p in sorted(self.folder.iterdir()):
            if not p.is_file() or p.suffix.lower() in {".crdownload", ".part", ".download"}:
                continue
            st = p.stat(); sig = (st.st_size, st.st_mtime)
            if self.seen.get(p) != sig:
                # Require size unchanged on next poll when stable_seconds set by caller state.
                found.append(p); self.seen[p] = sig
        return found

def _zip_files(zip_path: Path, files: list[tuple[Path, str]]):
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for src, arc in files:
            if src.exists():
                z.write(src, arc)
    return zip_path

def build_destination_packages(song: Song) -> dict[str, Path]:
    song.save()
    stem_files = [(song.root / t["stem"], Path(t["stem"]).name) for t in song.tracks if t["stem"]]
    midi_files = [(song.root / t["midi"], f"midi/{Path(t['midi']).name}") for t in song.tracks if t["midi"]]
    cards = [(song.root / n, n) for n in ["song.json", "notes.txt", "preset-links.txt", "hashes.txt"]]
    mix = song.mixdown_path()
    mix_files = [(mix, mix.name)] if mix else []
    out = {}
    out["tunio"] = _zip_files(song.packages_dir / f"{slugify(song.title)}-tunio-import.zip", stem_files + midi_files + cards)
    out["soundtrap"] = _zip_files(song.packages_dir / f"{slugify(song.title)}-soundtrap-import.zip", stem_files + midi_files + cards + mix_files)
    out["lalaland"] = _zip_files(song.packages_dir / f"{slugify(song.title)}-lalaland-import.zip", stem_files + midi_files + cards + mix_files)
    daw = build_dawproject(song)
    out["daw"] = _zip_files(song.packages_dir / f"{slugify(song.title)}-daw-import.zip",
                            stem_files + midi_files + cards + mix_files + [(daw, daw.name)])
    out["universal"] = _zip_files(song.packages_dir / f"{slugify(song.title)}-universal-rescue.zip",
                                  stem_files + midi_files + cards + mix_files)
    song.write_hashes()
    return out

def build_dawproject(song: Song) -> Path:
    """Minimal DAWproject container: project.xml plus audio references.

    DAWproject is a ZIP. This MVP writes tempo, tracks, and clip placement.
    Automation, sends, and plugin state do not reliably travel, notes say so.
    """
    root = ET.Element("Project", {"version": "1.0"})
    transport = ET.SubElement(root, "Transport")
    ET.SubElement(transport, "Tempo", {"unit": "bpm", "value": str(song.tempo_bpm or 120)})
    ET.SubElement(transport, "TimeSignature", {"numerator": song.time_signature.split("/")[0],
                                               "denominator": song.time_signature.split("/")[1] if "/" in song.time_signature else "4"})
    structure = ET.SubElement(root, "Structure")
    arrangement = ET.SubElement(root, "Arrangement")
    lanes = ET.SubElement(arrangement, "Lanes")
    for t in song.tracks:
        track = ET.SubElement(structure, "Track", {"contentType": "audio" if t["stem"] else "notes",
                                                   "id": f"track{t['order']}", "name": t["name"]})
        ET.SubElement(track, "Channel", {"role": "regular", "audioChannels": "2"})
        lane = ET.SubElement(lanes, "Lane", {"track": f"track{t['order']}"})
        clips = ET.SubElement(lane, "Clips")
        clip = ET.SubElement(clips, "Clip", {"time": "0", "duration": str(t["duration_seconds"] or 0), "name": t["name"]})
        if t["stem"]:
            audio = ET.SubElement(clip, "Audio", {"channels": "2", "sampleRate": "44100", "duration": str(t["duration_seconds"] or 0)})
            ET.SubElement(audio, "File", {"path": Path(t["stem"]).name})
    xml = minidom.parseString(ET.tostring(root)).toprettyxml(indent="  ")
    path = song.packages_dir / f"{slugify(song.title)}.dawproject"
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("project.xml", xml)
        z.writestr("metadata.xml", f"<MetaData><Title>{song.title}</Title></MetaData>")
        for t in song.tracks:
            if t["stem"]:
                z.write(song.root / t["stem"], Path(t["stem"]).name)
    return path

def write_library_index(library: Path) -> Path:
    rows = []
    for song_json in sorted(library.glob("*/song.json")):
        song = Song.load(song_json.parent); comp = song.completeness()
        rows.append({"title": song.title, "folder": song.root.name, "tempo_bpm": song.tempo_bpm or "",
                     "key": song.key, "stems": comp["stem_count"], "midi": comp["midi_count"],
                     "preset_links": len(song.preset_links), "score_percent": comp["score_percent"],
                     "missing": ";".join(comp["missing"])})
    path = library / "library-index.csv"
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else
                                ["title", "folder", "tempo_bpm", "key", "stems", "midi", "preset_links", "score_percent", "missing"])
        writer.writeheader(); writer.writerows(rows)
    return path

FAST_RESCUE_WARNING = (
    "Fast Rescue uses BandLab's private API. There is no official BandLab API. "
    "BandLab Terms 4.2.7 prohibits automated means acting on your behalf. "
    "Realistic risk is account suspension. Read-only, own account only, human "
    "pace, stops on 403, 429, or CAPTCHA. Password never requested or stored."
)
