"""Automatic Fast Rescue: opt-in, read-only BandLab private API lane.

Clean implementation informed by bandlab-mcp by BerkantACUN (MIT), credited
in CREDITS.md and app About. No password is requested or stored. The user
signs in in a browser; only the resulting refresh/session token is kept,
in the OS credential store when available, else a private local file.
Requests are serialized at human pace and stop hard on 403/429/CAPTCHA.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import wave
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from .core import (Song, build_destination_packages, create_song, slugify,
                   write_library_index)

API_BASE = "https://www.bandlab.com/api/v1.3"
OAUTH_AUTHORIZE = "https://accounts.bandlab.com/oauth/connect/authorize"
OAUTH_TOKEN = "https://accounts.bandlab.com/oauth/connect/token"
OAUTH_CLIENT_ID = "bandlab_web"
OAUTH_REDIRECT = "https://www.bandlab.com/auth/bandlab/callback"
USER_AGENT = "BandLab-Rescue/0.2.0.5 (+local own-account rescue)"
MIN_INTERVAL_SECONDS = 1.2

FAST_RESCUE_WARNING = (
    "Fast Rescue uses BandLab's private API. There is no official BandLab API. "
    "BandLab Terms 4.2.7 prohibits automated means acting on your behalf. "
    "Realistic risk is account suspension. This tool is read-only, own account "
    "only, human pace, and stops on 403, 429, or CAPTCHA. Your password is "
    "never requested or stored. Continue only if you accept that risk."
)

Progress = Callable[[str, float], None]


class FastRescueError(RuntimeError):
    pass


class StopRescue(FastRescueError):
    """Hard stop: 403, 429, CAPTCHA, or auth rejection. Never retry blindly."""


# ---------------------------------------------------------------- session store
class SessionStore:
    """Refresh token in OS credential store, private-file fallback.

    Windows: Credential Manager via ctypes CredWriteW/CredReadW.
    macOS: Keychain via `security` CLI. Linux/other: ~/.bandlab-rescue/
    session.json mode 0600. Disconnect deletes it everywhere we put it.
    """
    TARGET = "BandLabRescue/BandLabSession"

    def __init__(self, fallback_dir: Path | None = None):
        self.fallback = (fallback_dir or Path.home() / ".bandlab-rescue") / "session.json"

    def save(self, data: dict) -> str:
        blob = json.dumps(data)
        if sys.platform.startswith("win") and self._win_write(blob):
            return "Windows Credential Manager"
        if sys.platform == "darwin" and self._mac_write(blob):
            return "macOS Keychain"
        self.fallback.parent.mkdir(parents=True, exist_ok=True)
        self.fallback.write_text(blob, encoding="utf-8")
        try:
            os.chmod(self.fallback, 0o600)
        except OSError:
            pass
        return f"private local file {self.fallback}"

    def load(self) -> dict | None:
        raw = None
        if sys.platform.startswith("win"):
            raw = self._win_read()
        elif sys.platform == "darwin":
            raw = self._mac_read()
        if not raw and self.fallback.exists():
            try:
                raw = self.fallback.read_text(encoding="utf-8")
            except OSError:
                raw = None
        if not raw:
            return None
        try:
            return json.loads(raw)
        except ValueError:
            return None

    def clear(self) -> None:
        if sys.platform.startswith("win"):
            self._win_delete()
        elif sys.platform == "darwin":
            subprocess.run(["security", "delete-generic-password", "-s", self.TARGET],
                           capture_output=True)
        try:
            self.fallback.unlink()
        except OSError:
            pass

    # Windows Credential Manager through ctypes, no third-party dependency.
    def _win_cred_struct(self):
        import ctypes
        from ctypes import wintypes

        class CREDENTIAL(ctypes.Structure):
            _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
                        ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
                        ("LastWritten", wintypes.FILETIME),
                        ("CredentialBlobSize", wintypes.DWORD),
                        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                        ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
                        ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
                        ("UserName", wintypes.LPWSTR)]
        return ctypes, CREDENTIAL

    def _win_write(self, blob: str) -> bool:
        try:
            ctypes, CREDENTIAL = self._win_cred_struct()
            data = blob.encode("utf-16-le")
            buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
            cred = CREDENTIAL()
            cred.Type = 1  # CRED_TYPE_GENERIC
            cred.TargetName = self.TARGET
            cred.CredentialBlobSize = len(data)
            cred.CredentialBlob = buf
            cred.Persist = 2  # CRED_PERSIST_LOCAL_MACHINE
            cred.UserName = "BandLab"
            return bool(ctypes.windll.advapi32.CredWriteW(ctypes.byref(cred), 0))
        except Exception:
            return False

    def _win_read(self) -> str | None:
        try:
            ctypes, CREDENTIAL = self._win_cred_struct()
            ptr = ctypes.POINTER(CREDENTIAL)()
            if not ctypes.windll.advapi32.CredReadW(self.TARGET, 1, 0, ctypes.byref(ptr)):
                return None
            cred = ptr.contents
            raw = ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize)
            ctypes.windll.advapi32.CredFree(ptr)
            return raw.decode("utf-16-le")
        except Exception:
            return None

    def _win_delete(self) -> None:
        try:
            import ctypes
            ctypes.windll.advapi32.CredDeleteW(self.TARGET, 1, 0)
        except Exception:
            pass

    def _mac_write(self, blob: str) -> bool:
        r = subprocess.run(["security", "add-generic-password", "-U", "-s", self.TARGET,
                            "-a", "BandLab", "-w", blob], capture_output=True)
        return r.returncode == 0

    def _mac_read(self) -> str | None:
        r = subprocess.run(["security", "find-generic-password", "-s", self.TARGET, "-w"],
                           capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else None


# ---------------------------------------------------------------- OAuth sign-in
@dataclass
class SignInAttempt:
    authorize_url: str
    code_verifier: str
    state: str


def begin_sign_in() -> SignInAttempt:
    """Browser sign-in URL matching BandLab web's own authorize request.

    Verified against BandLab's public authorize page Dec 30, 2026: client
    bandlab_web, same scope/redirect, 10-character nonce, and state as
    base64 JSON {"path": <return path>}. The 0.2.0.1 build sent a random
    opaque state plus PKCE parameters BandLab web does not send; its
    callback could not decode that state and forwarded to /500. No PKCE:
    this public client does not use it in the observed web flow.
    """
    marker = secrets.token_urlsafe(18)
    return_path = f"https://www.bandlab.com/library?bandlabRescue={marker}"
    state = base64.b64encode(
        json.dumps({"path": return_path}, separators=(",", ":")).encode()).decode()
    nonce = "".join(secrets.choice("abcdefghijklmnopqrstuvwxyz0123456789")
                    for _ in range(10))
    params = {
        "client_id": OAUTH_CLIENT_ID,
        "scope": "openid profile email linked_accounts offline_access",
        "response_type": "code",
        "response_mode": "fragment",
        "redirect_uri": OAUTH_REDIRECT,
        "nonce": nonce,
        "prompt": "login",
        "state": state,
    }
    return SignInAttempt(f"{OAUTH_AUTHORIZE}?{urllib.parse.urlencode(params)}",
                         "", state)


def extract_callback_code(text: str, expected_state: str | None = None) -> str:
    """Pull the authorization code out of the intercepted callback URL."""
    text = text.strip()
    if not text:
        raise FastRescueError("Embedded sign-in did not capture a callback. Press Sign in to BandLab to retry.")
    if "://" not in text and "#" not in text and "code=" not in text:
        return text  # raw code captured by embedded window
    frag = text.split("#", 1)[1] if "#" in text else text.split("?", 1)[-1]
    q = urllib.parse.parse_qs(frag)
    if q.get("error"):
        raise FastRescueError(f"BandLab sign-in returned error: {q['error'][0]}")
    if expected_state and q.get("state") and q["state"][0] != expected_state:
        raise FastRescueError("Sign-in state mismatch. Start sign-in again.")
    code = (q.get("code") or [""])[0]
    if not code:
        raise FastRescueError("No code found in that address. Copy the full address after BandLab sign-in finishes.")
    return code


# ---------------------------------------------------------------- API client
class BandLabClient:
    """Read-only private API client. Only POSTs are OAuth token exchanges."""

    def __init__(self, store: SessionStore | None = None,
                 api_base: str = API_BASE, token_url: str = OAUTH_TOKEN,
                 min_interval: float = MIN_INTERVAL_SECONDS,
                 opener=None, sleep=time.sleep, clock=time.monotonic):
        self.store = store or SessionStore()
        self.api_base = api_base.rstrip("/")
        self.token_url = token_url
        self.min_interval = min_interval
        self._open = opener or urllib.request.urlopen
        self._sleep = sleep
        self._clock = clock
        self._last_call = 0.0
        self._access_token: str | None = None
        self._expires_at = 0.0

    # -- auth
    def complete_sign_in(self, attempt: SignInAttempt, captured_callback: str) -> str:
        code = extract_callback_code(captured_callback, attempt.state)
        form = {
            "grant_type": "authorization_code", "client_id": OAUTH_CLIENT_ID,
            "code": code, "redirect_uri": OAUTH_REDIRECT,
        }
        if attempt.code_verifier:
            form["code_verifier"] = attempt.code_verifier
        result = self._token_post(form)
        return self._accept_tokens(result)

    def connect_with_refresh_token(self, refresh_token: str) -> str:
        """Accept refresh token captured by the embedded sign-in window only."""
        result = self._token_post({
            "grant_type": "refresh_token", "client_id": OAUTH_CLIENT_ID,
            "refresh_token": refresh_token.strip(),
        })
        return self._accept_tokens(result, fallback_refresh=refresh_token.strip())

    def _accept_tokens(self, result: dict, fallback_refresh: str | None = None) -> str:
        access = result.get("access_token") or result.get("sessionKey")
        if not access:
            raise FastRescueError("BandLab token response had no access token.")
        refresh = result.get("refresh_token") or result.get("refreshToken") or fallback_refresh
        self._access_token = access
        self._expires_at = time.time() + float(result.get("expires_in") or 3600)
        where = self.store.save({"refresh_token": refresh,
                                 "access_token": access,
                                 "expires_at": self._expires_at})
        return where

    def has_session(self) -> bool:
        data = self.store.load()
        return bool(data and (data.get("refresh_token") or data.get("access_token")))

    def disconnect(self) -> None:
        self._access_token = None
        self.store.clear()

    def _token(self) -> str:
        if self._access_token and time.time() < self._expires_at - 60:
            return self._access_token
        data = self.store.load() or {}
        if data.get("access_token") and time.time() < float(data.get("expires_at") or 0) - 60:
            self._access_token = data["access_token"]
            self._expires_at = float(data["expires_at"])
            return self._access_token
        refresh = data.get("refresh_token")
        if not refresh:
            raise StopRescue("Not signed in. Use Sign in to BandLab first.")
        try:
            result = self._token_post({
                "grant_type": "refresh_token", "client_id": OAUTH_CLIENT_ID,
                "refresh_token": refresh,
            })
        except FastRescueError:
            # Legacy v1.3 token route, still auth only, no account writes.
            result = self._json_request(
                "POST", f"{self.api_base}/authorizations",
                body={"provider": "Token", "refreshToken": refresh}, auth=False)
            result = {"access_token": result.get("sessionKey"),
                      "refresh_token": result.get("refreshToken") or refresh,
                      "expires_in": 3600}
        self._accept_tokens(result, fallback_refresh=refresh)
        return self._access_token

    def _token_post(self, form: dict) -> dict:
        return self._json_request("POST", self.token_url, form=form, auth=False)

    # -- transport, human pace, hard stops
    def _pace(self):
        wait = self._last_call + self.min_interval - self._clock()
        if wait > 0:
            self._sleep(wait)
        self._last_call = self._clock()

    def _json_request(self, method: str, url: str, body=None, form=None,
                      auth: bool = True) -> dict:
        self._pace()
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT,
                   "Referer": "https://www.bandlab.com/",
                   "x-client-id": "BandLab-Web"}
        data = None
        if form is not None:
            data = urllib.parse.urlencode(form).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if auth:
            headers["Authorization"] = f"Bearer {self._token()}"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self._open(req) as resp:
                text = resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8", "replace") if hasattr(e, "read") else ""
            self._raise_for_status(e.code, url, text)
        self._check_captcha(text, url)
        try:
            return json.loads(text) if text.strip() else {}
        except ValueError:
            raise FastRescueError(f"BandLab returned non-JSON for {url}")

    def _raise_for_status(self, status: int, url: str, text: str):
        low = text.lower()
        if status in (403, 429) or "captcha" in low or "are you a robot" in low:
            raise StopRescue(
                f"BandLab stopped us with HTTP {status}. Rescue halted, nothing "
                f"retried. Wait, sign in normally in your browser, then resume. ({url})")
        if status == 401:
            raise StopRescue("BandLab session rejected (HTTP 401). Sign in again, then resume.")
        raise FastRescueError(f"BandLab HTTP {status} for {url}: {text[:200]}")

    def _check_captcha(self, text: str, url: str):
        low = text[:4000].lower()
        if "captcha" in low and ("verify" in low or "robot" in low):
            raise StopRescue(f"BandLab presented a CAPTCHA. Rescue halted. ({url})")

    def get(self, path: str, query: dict | None = None) -> dict:
        url = f"{self.api_base}{path}"
        if query:
            clean = {k: v for k, v in query.items() if v is not None}
            if clean:
                url += "?" + urllib.parse.urlencode(clean)
        return self._json_request("GET", url)

    def list_all(self, path: str, limit: int = 100000) -> list[dict]:
        items, after = [], None
        while len(items) < limit:
            page = self.get(path, {"limit": min(20, limit - len(items)), "after": after})
            batch = page.get("data") or []
            items.extend(batch)
            paging = page.get("paging") or {}
            after = (paging.get("cursors") or {}).get("after") or paging.get("nextCursor")
            if not after or not batch:
                break
        return items[:limit]

    def download(self, url: str, dest: Path, progress: Progress | None = None,
                 label: str = "") -> Path:
        """Resumable download. Existing complete file is kept. .part resumes
        with Range when the server allows it."""
        if dest.exists() and dest.stat().st_size > 0:
            return dest
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_suffix(dest.suffix + ".part")
        self._pace()
        headers = {"User-Agent": USER_AGENT, "Referer": "https://www.bandlab.com/"}
        # Signed CDN URLs usually need no auth; same-host API URLs do.
        if url.startswith(self.api_base) or "bandlab.com/api/" in url:
            headers["Authorization"] = f"Bearer {self._token()}"
        existing = part.stat().st_size if part.exists() else 0
        if existing:
            headers["Range"] = f"bytes={existing}-"
        req = urllib.request.Request(url, headers=headers)
        try:
            resp = self._open(req)
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8", "replace") if hasattr(e, "read") else ""
            if e.code == 416 and existing:  # range past end: part is complete
                part.replace(dest)
                return dest
            self._raise_for_status(e.code, url, text)
            raise
        with resp:
            status = getattr(resp, "status", 200)
            mode = "ab" if (existing and status == 206) else "wb"
            total = resp.headers.get("Content-Length")
            total = int(total) + (existing if mode == "ab" else 0) if total else None
            done = existing if mode == "ab" else 0
            with part.open(mode) as out:
                while True:
                    chunk = resp.read(1024 * 256)
                    if not chunk:
                        break
                    out.write(chunk)
                    done += len(chunk)
                    if progress and total:
                        progress(label or dest.name, done / total)
        part.replace(dest)
        return dest


# ---------------------------------------------------------------- extraction
def _walk(obj, key_pred):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if key_pred(k.lower()):
                yield k, v
            yield from _walk(v, key_pred)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk(v, key_pred)


def audio_url(sample: dict | None) -> str | None:
    if not isinstance(sample, dict):
        return None
    for key in ("audioUrl", "file", "url", "downloadUrl", "streamUrl"):
        val = sample.get(key)
        if isinstance(val, str) and val.startswith("http"):
            return val
    return None


def extract_metadata(revision: dict, song_meta: dict) -> dict:
    metronome = revision.get("metronome") or {}
    signature = metronome.get("signature") or {}
    lyrics = ""
    raw_lyrics = revision.get("lyrics")
    if isinstance(raw_lyrics, dict):
        lyrics = raw_lyrics.get("content") or ""
    elif isinstance(raw_lyrics, str):
        lyrics = raw_lyrics
    if not lyrics:
        for _k, v in _walk(revision, lambda k: k == "lyrics"):
            if isinstance(v, dict) and v.get("content"):
                lyrics = v["content"]; break
            if isinstance(v, str) and len(v) > 20:
                lyrics = v; break
    sections = []
    for key in ("sections", "markers", "sectionMarkers"):
        val = revision.get(key)
        if isinstance(val, list):
            for s in val:
                if isinstance(s, dict):
                    sections.append({"bar": s.get("bar") or s.get("startBar") or "",
                                     "name": s.get("name") or s.get("title") or "",
                                     "start_seconds": s.get("startPosition") or s.get("start")})
            if sections:
                break
    autopitch = []
    for track in revision.get("tracks") or []:
        for k, v in _walk(track, lambda k: "autopitch" in k or k in
                          ("pitchcorrection", "vocaltuning", "autotune")):
            if isinstance(v, dict) and v:
                autopitch.append({"track": track.get("name") or "Vocal",
                                  "key": v.get("key") or revision.get("key") or "",
                                  "scale": v.get("scale") or "",
                                  "intensity": v.get("intensity") or v.get("amount") or "",
                                  "style": v.get("style") or v.get("preset") or "",
                                  "raw": v})
    preset_links, preset_recipes = [], []
    for track in revision.get("tracks") or []:
        data = track.get("effectsData") or {}
        link = data.get("link")
        if isinstance(link, str) and link.startswith("http") and link not in preset_links:
            preset_links.append(link)
        if track.get("effects"):
            preset_recipes.append({
                "track": track.get("name") or "", "type": track.get("type") or "",
                "preset_name": data.get("displayName"),
                "original_preset_id": data.get("originalPresetId"),
                "preset_link": link, "effects": track.get("effects"),
                "volume": track.get("volume"), "pan": track.get("pan"),
                "fx_mix": track.get("fxMix"), "aux_sends": track.get("auxSends"),
            })
    return {
        "title": (revision.get("song") or {}).get("name") or song_meta.get("name") or "Untitled",
        "tempo_bpm": metronome.get("bpm"),
        "time_signature": f"{signature.get('notesCount') or 4}/{signature.get('noteValue') or 4}",
        "key": revision.get("key") or "",
        "lyrics": lyrics or "",
        "description": revision.get("description") or song_meta.get("description") or "",
        "sections": sections,
        "autopitch": autopitch,
        "preset_links": preset_links,
        "preset_recipes": preset_recipes,
        "mastering": revision.get("mastering") or {},
        "aux_channels": revision.get("auxChannels") or [],
    }


def note_events(track: dict) -> list[dict]:
    """Tolerant MIDI note extraction from revision track trees.

    Handles note dicts under notes/events/pattern keys with common field
    spellings. Integer-only pattern arrays have no documented encoding in
    the sources inspected, so they are preserved raw in provenance and
    reported missing instead of guessed into wrong notes.
    """
    events = []
    for _k, v in _walk(track, lambda k: k in ("notes", "noteevents", "events", "midinotes")):
        if not isinstance(v, list):
            continue
        for n in v:
            if not isinstance(n, dict):
                continue
            pitch = n.get("pitch", n.get("note", n.get("midiNote", n.get("key"))))
            if not isinstance(pitch, (int, float)) or not (0 <= int(pitch) <= 127):
                continue
            start = n.get("start", n.get("startPosition", n.get("position", n.get("time", 0))))
            end = n.get("end", n.get("endPosition"))
            duration = n.get("duration", n.get("length"))
            if duration is None and isinstance(end, (int, float)):
                duration = float(end) - float(start or 0)
            events.append({
                "pitch": int(pitch), "start": float(start or 0),
                "duration": float(duration or 0.5),
                "velocity": int(n.get("velocity", n.get("vel", 96)) or 96),
                "unit": n.get("unit") or "",
            })
    return events


def write_midi(path: Path, events: list[dict], bpm: float) -> None:
    """Standard MIDI File, format 0, 480 ticks per quarter.

    Event start/duration are treated as beats when unit says so or values
    look like beats; seconds are converted with tempo when unit=seconds.
    """
    ticks = 480
    sec_per_beat = 60.0 / bpm if bpm else 0.5
    msgs = []
    for e in events:
        start, dur = e["start"], max(e["duration"], 0.05)
        if e.get("unit") in ("seconds", "second", "s"):
            start, dur = start / sec_per_beat, dur / sec_per_beat
        on = int(round(start * ticks))
        off = int(round((start + dur) * ticks))
        msgs.append((on, 0x90, e["pitch"], max(1, min(127, e["velocity"]))))
        msgs.append((off, 0x80, e["pitch"], 0))
    msgs.sort(key=lambda m: (m[0], m[1]))

    def vlq(n: int) -> bytes:
        out = [n & 0x7F]
        n >>= 7
        while n:
            out.append(0x80 | (n & 0x7F)); n >>= 7
        return bytes(reversed(out))

    track = b"\x00\xff\x51\x03" + int(60_000_000 / (bpm or 120)).to_bytes(3, "big")
    last = 0
    for tick, status, pitch, vel in msgs:
        track += vlq(max(0, tick - last)) + bytes([status, pitch, vel])
        last = tick
    track += b"\x00\xff\x2f\x00"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"MThd" + struct.pack(">IHHH", 6, 0, 1, ticks) +
                     b"MTrk" + struct.pack(">I", len(track)) + track)


def _read_wav(path: Path):
    with wave.open(str(path), "rb") as w:
        params = (w.getnchannels(), w.getsampwidth(), w.getframerate())
        frames = w.readframes(w.getnframes())
    return params, frames


def _to_wav(src: Path, dest: Path) -> Path | None:
    if src.suffix.lower() == ".wav":
        if src != dest:
            shutil.copy2(src, dest)
        return dest
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    r = subprocess.run([ffmpeg, "-y", "-v", "error", "-i", str(src),
                        "-ar", "44100", str(dest)], capture_output=True)
    return dest if r.returncode == 0 and dest.exists() else None


def reconstruct_stem(regions: list[dict], sample_files: dict[str, Path],
                     dest: Path, song_seconds: float) -> dict:
    """Place region audio at startPosition seconds into an aligned WAV.

    Dry reconstruction: region gain and fades applied, track effects are
    preserved as preset recipe, not printed. Playback-rate or pitch-shifted
    regions are placed as-is and flagged, never silently claimed exact.
    """
    rate, channels, width = 44100, 2, 2
    total = int(max(song_seconds, 0.1) * rate)
    mix = [0.0] * (total * channels)
    placed, flagged = 0, []
    for region in regions:
        sample_id = region.get("sampleId") or region.get("sample_id")
        src = sample_files.get(str(sample_id))
        if not src or not src.exists():
            continue
        wav_path = src if src.suffix.lower() == ".wav" else _to_wav(
            src, src.with_suffix(".converted.wav"))
        if not wav_path:
            flagged.append(f"region audio {src.name} needs ffmpeg to decode")
            continue
        try:
            (ch, sw, sr), frames = _read_wav(wav_path)
        except Exception as exc:
            flagged.append(f"could not read {src.name}: {exc}")
            continue
        if sw != 2:
            flagged.append(f"{src.name} is {sw * 8}-bit, skipped in stem mix")
            continue
        samples = struct.unpack(f"<{len(frames) // 2}h", frames)
        start_s = float(region.get("startPosition") or 0)
        end_s = float(region.get("endPosition") or (start_s + len(samples) / ch / sr))
        offset_s = float(region.get("sampleOffset") or 0)
        gain = float(region.get("gain") or 1)
        fade_in = float(region.get("fadeIn") or 0)
        fade_out = float(region.get("fadeOut") or 0)
        if (region.get("playbackRate") or 1) != 1 or (region.get("pitchShift") or 0) != 0:
            flagged.append("playbackRate/pitchShift region placed unprocessed")
        src_start = int(offset_s * sr)
        want = int(max(0.0, end_s - start_s) * sr)
        dst_start = int(start_s * rate)
        for i in range(want):
            si = src_start + int(i * sr / rate)
            if si * ch >= len(samples):
                break
            di = dst_start + i
            if di >= total:
                break
            t = i / rate
            g = gain
            if fade_in and t < fade_in:
                g *= t / fade_in
            remain = (want - i) / rate
            if fade_out and remain < fade_out:
                g *= remain / fade_out
            for c in range(channels):
                val = samples[si * ch + min(c, ch - 1)] / 32768.0
                mix[di * channels + c] += val * g
        placed += 1
    if not placed:
        return {"placed": 0, "flagged": flagged}
    dest.parent.mkdir(parents=True, exist_ok=True)
    pcm = b"".join(struct.pack("<h", max(-32768, min(32767, int(v * 32767))))
                   for v in mix)
    with wave.open(str(dest), "wb") as w:
        w.setnchannels(channels); w.setsampwidth(width); w.setframerate(rate)
        w.writeframes(pcm)
    return {"placed": placed, "flagged": flagged}


# ---------------------------------------------------------------- bulk rescue
@dataclass
class RescueResult:
    songs_total: int = 0
    songs_done: int = 0
    songs_skipped_verified: int = 0
    failures: list[str] = field(default_factory=list)
    library: Path | None = None


def _ext_from_url(url: str, fallback: str = ".wav") -> str:
    path = urllib.parse.urlparse(url).path.lower()
    for ext in (".wav", ".m4a", ".mp3", ".flac", ".ogg", ".mid", ".midi"):
        if path.endswith(ext):
            return ext
    return fallback


def rescue_all(client: BandLabClient, library: Path,
               progress: Progress | None = None,
               consent: bool = False) -> RescueResult:
    if not consent:
        raise FastRescueError("Fast Rescue consent not given. Read the warning and tick the box.")
    library.mkdir(parents=True, exist_ok=True)
    state_path = library / ".fast-rescue-state.json"
    state = {}
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except ValueError:
            state = {}
    done_state: dict = state.setdefault("songs", {})

    def report(msg: str, frac: float):
        if progress:
            progress(msg, max(0.0, min(1.0, frac)))

    report("Scanning your BandLab library", 0.0)
    me = client.get("/me")
    user_id = me.get("id")
    if not user_id:
        raise FastRescueError("Could not determine your BandLab user id from /me.")
    songs = client.list_all(f"/users/{user_id}/songs")
    result = RescueResult(songs_total=len(songs), library=library)
    report(f"Found {len(songs)} songs", 0.02)

    for idx, song_meta in enumerate(songs):
        base = idx / max(len(songs), 1)
        span = 1 / max(len(songs), 1)
        song_id = str(song_meta.get("id") or idx)
        title = song_meta.get("name") or f"Untitled {idx + 1}"
        try:
            revisions = client.list_all(f"/songs/{song_id}/revisions")
            if not revisions:
                result.failures.append(f"{title}: no revisions returned")
                continue
            latest = max(revisions, key=lambda r: (r.get("modifiedOn") or
                                                   r.get("createdOn") or ""))
            revision_id = str(latest.get("id") or "")
            prior = done_state.get(song_id) or {}
            folder = library / slugify(title)
            if (prior.get("revision_id") == revision_id and prior.get("verified")
                    and (folder / "song.json").exists()):
                result.songs_skipped_verified += 1
                result.songs_done += 1
                report(f"Already rescued and verified: {title}", base + span)
                continue
            report(f"Rescuing {idx + 1} of {len(songs)}: {title}", base)
            revision = client.get(f"/revisions/{revision_id}")
            meta = extract_metadata(revision, song_meta)
            song = create_song(library, meta["title"])
            song.tempo_bpm = meta["tempo_bpm"]
            song.time_signature = meta["time_signature"]
            song.key = meta["key"]
            song.lyrics = meta["lyrics"]
            song.sections = meta["sections"]
            song.autopitch = meta["autopitch"]
            song.preset_links = meta["preset_links"]
            song.source = {"service": "BandLab", "lane": "fast-rescue-private-api",
                           "song_id": song_id, "revision_id": revision_id,
                           "captured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            song.ensure_dirs()
            prov = song.root / "provenance"
            (prov / "revision.json").write_text(
                json.dumps(revision, indent=2) + "\n", encoding="utf-8")
            (prov / "preset-recipes.json").write_text(
                json.dumps({"recipes": meta["preset_recipes"],
                            "mastering": meta["mastering"],
                            "aux_channels": meta["aux_channels"],
                            "description": meta["description"]}, indent=2) + "\n",
                encoding="utf-8")

            # Mixdown
            mix_url = audio_url(revision.get("mixdown"))
            song_seconds = 0.0
            if mix_url:
                ext = _ext_from_url(mix_url, ".m4a")
                dest = song.root / f"mixdown{ext}"
                client.download(mix_url, dest,
                                lambda label, f: report(f"{title}: mixdown", base + span * 0.2 * f))
                if ext != ".wav":
                    wav_dest = song.root / "mixdown.wav"
                    if _to_wav(dest, wav_dest):
                        dest.unlink(missing_ok=True)
                from .core import wav_duration
                song_seconds = wav_duration(song.mixdown_path() or dest) or 0.0
            tracks = revision.get("tracks") or []
            if not song_seconds:
                ends = [float(r.get("endPosition") or 0) for t in tracks
                        for r in (t.get("regions") or [])]
                song_seconds = max(ends) if ends else 180.0

            # Sample audio files by id
            samples = {}
            for sample in revision.get("samples") or []:
                if isinstance(sample, dict) and sample.get("id"):
                    samples[str(sample["id"])] = sample
            sample_files: dict[str, Path] = {}
            wanted_ids = {str(r.get("sampleId")) for t in tracks
                          for r in (t.get("regions") or []) if r.get("sampleId")}
            for n, sample_id in enumerate(sorted(wanted_ids)):
                sample = samples.get(sample_id) or {}
                url = audio_url(sample)
                if not url:
                    continue
                ext = _ext_from_url(url, ".wav")
                dest = prov / "region-audio" / f"{sample_id}{ext}"
                client.download(url, dest, lambda label, f, n=n: report(
                    f"{title}: region audio {n + 1} of {len(wanted_ids)}",
                    base + span * (0.2 + 0.4 * (n + f) / max(len(wanted_ids), 1))))
                sample_files[sample_id] = dest

            warnings = []
            for t_idx, track in enumerate(tracks, 1):
                name = track.get("name") or track.get("preset") or f"Track {t_idx}"
                safe = re.sub(r"[^A-Za-z0-9 _-]+", "", name).strip() or f"Track {t_idx}"
                regions_mix_url = audio_url(track.get("regionsMix"))
                if regions_mix_url:
                    ext = _ext_from_url(regions_mix_url, ".wav")
                    dest = song.stems_dir / f"{safe}{ext}"
                    client.download(regions_mix_url, dest)
                    if ext != ".wav":
                        _to_wav(dest, song.stems_dir / f"{safe}.wav")
                elif track.get("regions"):
                    out = reconstruct_stem(track["regions"], sample_files,
                                           song.stems_dir / f"{safe}.wav", song_seconds)
                    warnings.extend(f"{name}: {f}" for f in out["flagged"])
                    if not out["placed"]:
                        warnings.append(f"{name}: no region audio downloaded, stem missing")
                events = note_events(track)
                if events:
                    write_midi(song.midi_dir / f"{safe}.mid", events,
                               float(meta["tempo_bpm"] or 120))
                # MIDI file samples, if the revision carries them
                for _k, v in _walk(track, lambda k: k in ("midiurl", "midifile", "midi")):
                    if isinstance(v, str) and v.startswith("http") and ".mid" in v:
                        client.download(v, song.midi_dir / f"{safe}.mid")
            if warnings:
                (prov / "warnings.txt").write_text("\n".join(warnings) + "\n",
                                                   encoding="utf-8")
            song.save()
            packages = build_destination_packages(song)
            verify = song.verify()
            done_state[song_id] = {
                "title": meta["title"], "revision_id": revision_id,
                "verified": bool(verify["ok"] and verify["stem_count"]),
                "score_percent": verify["score_percent"],
                "missing": verify["missing"], "warnings": warnings,
                "packages": {k: str(v) for k, v in packages.items()},
            }
            state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
            write_library_index(library)
            result.songs_done += 1
            report(f"Done {title}: {verify['score_percent']}% complete, "
                   f"missing {', '.join(verify['missing']) or 'nothing'}",
                   base + span)
        except StopRescue:
            state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
            raise
        except Exception as exc:  # per-song failure, keep going, report plainly
            result.failures.append(f"{title}: {exc}")
            report(f"Failed {title}: {exc}", base + span)
    write_library_index(library)
    report("Rescue complete", 1.0)
    return result
