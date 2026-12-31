import base64, io, json, math, re, struct, sys, tempfile, unittest, wave, zipfile
from pathlib import Path
from urllib.parse import urlparse, parse_qs
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bandlab_rescue.fast import (BandLabClient, SessionStore, StopRescue,
                                 begin_sign_in, extract_callback_code, rescue_all)


def wav_bytes(seconds=1.0, freq=440):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(44100)
        w.writeframes(b"".join(struct.pack(
            "<h", int(10000 * math.sin(2 * math.pi * freq * i / 44100)))
            for i in range(int(seconds * 44100))))
    return buf.getvalue()


class Resp:
    def __init__(self, body, status=200, headers=None):
        self._body = body if isinstance(body, bytes) else body.encode()
        self.status = status
        self.headers = headers or {"Content-Length": str(len(self._body))}
        self._pos = 0
    def read(self, n=-1):
        if n < 0:
            chunk, self._pos = self._body[self._pos:], len(self._body)
            return chunk
        chunk = self._body[self._pos:self._pos + n]
        self._pos += len(chunk)
        return chunk
    def __enter__(self): return self
    def __exit__(self, *a): return False


class MockBandLab:
    """Mock private API. No real account, no network."""
    def __init__(self, fail_status=None):
        self.calls = []
        self.fail_status = fail_status
        self.mix = wav_bytes(2.0, 440)
        self.region = wav_bytes(1.0, 220)

    def __call__(self, req):
        url = req.full_url
        path = urlparse(url).path
        self.calls.append((req.get_method(), url))
        if self.fail_status and path.endswith("/me"):
            import urllib.error
            raise urllib.error.HTTPError(url, self.fail_status, "stop", {}, io.BytesIO(b"captcha verify robot"))
        if "oauth/connect/token" in url:
            return Resp(json.dumps({"access_token": "mock-access",
                                    "refresh_token": "mock-refresh",
                                    "expires_in": 3600}))
        if path.endswith("/me"):
            return Resp(json.dumps({"id": "user1", "username": "mock"}))
        if path.endswith("/users/user1/songs"):
            return Resp(json.dumps({"data": [
                {"id": "song1", "name": "Mock Song"},
                {"id": "song2", "name": "Second Song"}], "paging": {}}))
        if path.endswith("/revisions") and "/songs/" in path:
            sid = path.split("/")[ -2]
            return Resp(json.dumps({"data": [
                {"id": f"rev-{sid}", "createdOn": "2026-01-01T00:00:00Z",
                 "modifiedOn": "2026-01-02T00:00:00Z"}], "paging": {}}))
        if "/revisions/rev-" in path:
            return Resp(json.dumps({
                "id": path.rsplit("/", 1)[-1], "key": "C major",
                "description": "mock", "lyrics": {"content": "hello lyric"},
                "metronome": {"bpm": 120, "signature": {"notesCount": 4, "noteValue": 4}},
                "mastering": {"preset": "cdMaster"},
                "mixdown": {"id": "mix1", "file": "https://cdn.example/mixdown.wav"},
                "samples": [{"id": "sample1", "audioUrl": "https://cdn.example/region.wav"}],
                "sections": [{"bar": 1, "name": "Intro"}],
                "tracks": [{
                    "name": "Vocal", "type": "voice", "volume": 1, "pan": 0,
                    "effects": [{"slug": "compressor", "bypass": False,
                                 "params": {"threshold": -20}}],
                    "effectsData": {"displayName": "Studio Vocals",
                                    "link": "https://www.bandlab.com/preset/abc",
                                    "originalPresetId": "abc"},
                    "autoPitch": {"key": "C", "scale": "major",
                                  "intensity": 50, "style": "natural"},
                    "regions": [{"sampleId": "sample1", "startPosition": 0.5,
                                 "endPosition": 1.5, "gain": 1}],
                    "notes": [{"pitch": 60, "start": 0, "duration": 1, "velocity": 100},
                              {"pitch": 64, "start": 1, "duration": 1, "velocity": 90}],
                }],
            }))
        if url.endswith("mixdown.wav"):
            return Resp(self.mix)
        if url.endswith("region.wav"):
            return Resp(self.region)
        raise AssertionError(f"unexpected mock URL {url}")


class FastTest(unittest.TestCase):
    def make_client(self, td, mock):
        store = SessionStore(Path(td) / "session")
        store.save({"refresh_token": "mock-refresh"})
        return BandLabClient(store=store, api_base="https://mock.bandlab/api/v1.3",
                             token_url="https://mock.bandlab/oauth/connect/token",
                             min_interval=0, opener=mock, sleep=lambda s: None)

    def test_callback_code_and_state(self):
        attempt = begin_sign_in()
        url = f"https://www.bandlab.com/auth/bandlab/callback#code=abc123&state={attempt.state}"
        self.assertEqual(extract_callback_code(url, attempt.state), "abc123")
        with self.assertRaises(Exception):
            extract_callback_code(url.replace(attempt.state, "wrong"), attempt.state)

    def test_authorize_url_matches_bandlab_web_flow(self):
        # Regression: 0.2.0.1 random opaque state + PKCE forwarded to /500.
        attempt = begin_sign_in()
        q = parse_qs(urlparse(attempt.authorize_url).query)
        self.assertEqual(q["client_id"], ["bandlab_web"])
        self.assertEqual(q["scope"], ["openid profile email linked_accounts offline_access"])
        self.assertEqual(q["response_type"], ["code"])
        self.assertEqual(q["response_mode"], ["fragment"])
        self.assertEqual(q["redirect_uri"], ["https://www.bandlab.com/auth/bandlab/callback"])
        self.assertEqual(q["prompt"], ["login"])
        self.assertRegex(q["nonce"][0], r"^[a-z0-9]{10}$")
        self.assertNotIn("code_challenge", q)
        self.assertNotIn("code_challenge_method", q)
        state = json.loads(base64.b64decode(q["state"][0]))
        self.assertTrue(state["path"].startswith("https://www.bandlab.com/library?bandlabRescue="))

    def test_bulk_rescue_mock_and_resume(self):
        with tempfile.TemporaryDirectory() as td:
            mock = MockBandLab()
            client = self.make_client(td, mock)
            library = Path(td) / "library"
            seen = []
            result = rescue_all(client, library, consent=True,
                                progress=lambda m, f: seen.append((m, f)))
            self.assertEqual(result.songs_total, 2)
            self.assertEqual(result.songs_done, 2, result.failures)
            self.assertEqual(result.failures, [])
            song = library / "mock-song"
            data = json.loads((song / "song.json").read_text())
            self.assertEqual(data["tempo_bpm"], 120)
            self.assertEqual(data["key"], "C major")
            self.assertEqual(data["lyrics"], "hello lyric")
            self.assertEqual(data["preset_links"], ["https://www.bandlab.com/preset/abc"])
            self.assertTrue((song / "stems" / "Vocal.wav").exists())
            self.assertTrue((song / "midi" / "Vocal.mid").exists())
            self.assertTrue((song / "mixdown.wav").exists())
            self.assertTrue((song / "provenance" / "revision.json").exists())
            self.assertTrue((song / "provenance" / "preset-recipes.json").exists())
            tunio = song / "packages" / "mock-song-tunio-import.zip"
            with zipfile.ZipFile(tunio) as z:
                self.assertIn("Vocal.wav", z.namelist())
                self.assertIn("midi/Vocal.mid", z.namelist())
            self.assertEqual(seen[-1][1], 1.0)
            # Resume: verified songs skip, no revision detail refetch.
            mock2 = MockBandLab()
            client2 = self.make_client(td, mock2)
            result2 = rescue_all(client2, library, consent=True)
            self.assertEqual(result2.songs_skipped_verified, 2)
            self.assertFalse(any("/revisions/rev-" in u for _m, u in mock2.calls))

    def test_consent_required_and_hard_stop(self):
        with tempfile.TemporaryDirectory() as td:
            client = self.make_client(td, MockBandLab())
            with self.assertRaises(Exception):
                rescue_all(client, Path(td) / "lib", consent=False)
            client2 = self.make_client(td, MockBandLab(fail_status=429))
            with self.assertRaises(StopRescue):
                rescue_all(client2, Path(td) / "lib2", consent=True)


if __name__ == "__main__":
    unittest.main()
