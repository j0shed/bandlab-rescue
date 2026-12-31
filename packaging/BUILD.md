# Build BandLab Rescue installers

Windows user path, no Python guide: double-click
`Run BandLab Rescue on Windows.cmd`. Missing Python installs
automatically through winget, then the app starts.

Windows installer: double-click `Build-Windows-Installer.cmd` on
Windows. It installs Python if needed, creates .venv, installs
PyInstaller and PySide6 (embedded sign-in window), builds
dist\BandLab Rescue\BandLab Rescue.exe, then Inno Setup installer
when iscc is present. Signing needs a certificate, not included.

Mac: PyInstaller build on Mac, notarization needs Apple Developer ID.

Verify: python -m unittest discover -s tests -v
Real BandLab account proof requires a test on the user's machine.

---
# Build BandLab Rescue installers

Source runs anywhere Python 3.11+ runs. Installers use PyInstaller, build on
each target operating system. Cross-building Windows from Mac or Linux is not
supported by PyInstaller.

## Windows

```powershell
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install pyinstaller
pyinstaller packaging\bandlab-rescue.spec
```

Output: dist\BandLab Rescue\BandLab Rescue.exe. Wrap that folder with Inno
Setup or NSIS for a signed installer. Code signing needs a Windows code
signing certificate, not included.

## Mac

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install pyinstaller
pyinstaller packaging/bandlab-rescue.spec
```

Output: dist/BandLab Rescue.app. Notarization needs an Apple Developer ID,
not included. Unsigned builds show Gatekeeper warnings, say so on the
download page, never tell users to disable security globally.

## Verify before release

```bash
python -m unittest discover -s tests -v
python tools_make_sample.py
```

Open the built app, create a song, watch a test Downloads folder, make
packages, then manually import the Tunio ZIP into Tunio, confirm tempo,
paste preset links. Automatic upload to a destination endpoint is not
implemented yet; automatic rescue is local download and packaging only.
