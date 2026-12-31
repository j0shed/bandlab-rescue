# BandLab Rescue

Version 0.2.0.5. Automatic local rescue, not a guide.

One button bulk rescue: sign in to BandLab in the embedded window, press
**Rescue All Songs to This Computer**, every song is scanned, downloaded,
and packaged locally for Tunio, Soundtrap, Lalaland, Waveform/DAW, and
universal archive, with progress, resume, and verification.

**Upload to a Tunio or other destination endpoint is not automatic yet.**
Automatic rescue stops on this computer. There is no destination upload
code. You must import each finished package manually in Tunio, Soundtrap,
Lalaland, Waveform, or your DAW.

## Windows, no Python guide

Double-click **`Run BandLab Rescue on Windows.cmd`**. It checks `python`
first, then `python3`, then the known Python 3.13, 3.12, and 3.11 install
paths, and only tries `py` last. Each candidate must pass a Python 3.11+
and tkinter import check before it is used. Python is installed with winget
only when no working Python is found. Detection and startup errors are
written to `bandlab-rescue-launcher.log` beside the launcher. No commands
to type.

For a real installer, double-click **`Build-Windows-Installer.cmd`** on
Windows. It installs Python if needed, builds the app with PyInstaller
plus the embedded BandLab sign-in window, and builds an Inno Setup
installer when Inno Setup is present. Signing needs a code signing
certificate, not included.

## How automatic rescue works

1. Tick the consent box. Fast Rescue uses BandLab's private API. There is
   no official BandLab API. BandLab Terms 4.2.7 prohibits automated means
   acting on your behalf. Realistic risk is account suspension.
2. Press **Sign in to BandLab**. An embedded BandLab sign-in window
   opens. You sign in on BandLab's own page. This app never sees or
   stores your password. The sign-in redirect is intercepted inside
   that window before BandLab's callback page can forward to /500.
   Nothing to copy or paste, no browser history needed. There is no
   system-browser or token paste fallback. The Windows launcher installs
   the embedded window component automatically. If that component fails,
   the app and launcher show a clear retry and install error.
3. Press **Rescue All Songs to This Computer**. It scans your library,
   takes the latest revision of every song, downloads mixdown and region
   audio, reconstructs aligned track stems, writes MIDI where note data
   is exposed, captures tempo, time signature, key, lyrics, sections,
   AutoPitch settings, preset share links and full effect-chain recipes
   where the API exposes them, then makes all destination packages.
4. Progress shows percent per song. Verified songs skip on rerun.
   Partial downloads resume. Failures list per song, plainly.
5. Import each finished package yourself in the destination app.
   BandLab Rescue does not upload songs or packages to Tunio or any
   competitor endpoint.

Session token stays on your computer: Windows Credential Manager or
macOS Keychain when available, else a private local file. Disconnect
deletes it. Read-only: the only POSTs are OAuth token exchanges.
Requests are serialized at human pace, 1.2 seconds apart, and stop hard
on HTTP 403, 429, or CAPTCHA. No retry loops, no social automation.

## Honest limits

- API stems are reconstructed dry from region audio with gain and fades.
  BandLab effects are preserved as preset links plus full effect-chain
  recipes, not printed into the stem. Official Library Download Stems
  prints effects; the manual fallback tab still auto-files those.
- MIDI is written when the revision exposes note events. Integer-only
  pattern data has no documented encoding in inspected sources; it is
  preserved raw in provenance and reported missing, never guessed.
- Tunio preset rebuild is close, not identical. AutoPitch must be set
  again from the captured card. BandLab instrument sounds do not export.
- Destination import is manual. Automatic download and packaging are
  local only; automatic upload to Tunio or another endpoint is not
  implemented yet.
- Playback-rate or pitch-shifted regions are placed unprocessed and
  flagged in provenance/warnings.txt.
- Mock API tests cover scan,
  download, MIDI, packaging, resume, consent, and hard stop.

## Song folder

```text
BandLab Rescue/
  library-index.csv
  my-song/
    stems/  midi/  mixdown.wav  song.json  notes.txt
    preset-links.txt  hashes.txt
    provenance/  revision.json, preset-recipes.json, region-audio/
    packages/    Tunio, Soundtrap, Lalaland, DAW, universal ZIP files
```

Manual finish in Tunio: Bring a song from BandLab, choose the Tunio ZIP,
confirm tempo from notes.txt, paste preset-links.txt in My presets,
set AutoPitch, paste lyrics. Repeat the manual import for each song and
for any other destination package.

## Credits and license

MIT. Credits in CREDITS.md and app About: Tunio by TFBCode,
bandlab-mcp by BerkantACUN (MIT) for private API research,
DAWproject by Bitwig, LYNX SHARE and LabBand studied only (AGPL).
Not affiliated with BandLab, Cakewalk, or Tunio.
