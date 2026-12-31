# Architecture

Automatic local download and packaging first. Manual destination import
afterward. Manual fallback second. Same package core.

Boundary: automatic rescue stops on the user computer. Upload to a
Tunio or other destination endpoint is not automatic yet, and no
destination upload code exists. The user imports each finished local
package manually in Tunio, Soundtrap, Lalaland, Waveform, or a DAW.

- `bandlab_rescue/fast.py`: Fast Rescue engine. Browser OAuth sign-in,
  OS credential store session, read-only private API client, human pace,
  hard stop 403/429/CAPTCHA, library scan, latest revision per song,
  mixdown and region audio download with resume, dry stem reconstruction,
  tolerant MIDI note extraction, metadata, preset links and recipes,
  per-song state, verification, destination packages.
- `bandlab_rescue/signin_window.py`: PySide6 WebEngine embedded BandLab
  sign-in, the only sign-in route. It captures the OAuth callback or
  refresh token inside the window. No system-browser route, no token or
  callback paste UI. Component failure shows a clear retry and install
  error.
- `bandlab_rescue/core.py`: shared song.json contract, manual fallback
  watcher and ingest, completeness, verification, Tunio, Soundtrap,
  Lalaland, DAWproject, universal packages. Phone shells later reuse it.
- `bandlab_rescue/app.py`: one-button local-rescue GUI. Consent, sign in,
  Rescue All Songs to This Computer, progress percent, disconnect, and
  a clear manual destination import notice. Manual fallback tab retained.
- Windows: `Run BandLab Rescue on Windows.cmd` auto-installs Python via
  winget when missing. `Build-Windows-Installer.cmd` builds PyInstaller
  app plus Inno Setup installer on Windows.

Security: no password field, no password storage, no telemetry, no
account with us, session token local only, disconnect deletes it.
Read-only API use, OAuth token POSTs only, serialized 1.2s pacing.
