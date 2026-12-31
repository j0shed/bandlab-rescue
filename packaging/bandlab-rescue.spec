# PyInstaller spec, build on Windows for Windows, on Mac for Mac.
import sys
from pathlib import Path
root = Path(SPECPATH).parent
a = Analysis([str(root / "bandlab_rescue" / "__main__.py")],
             pathex=[str(root)], binaries=[], datas=[], hiddenimports=["bandlab_rescue.fast", "bandlab_rescue.signin_window"],
             hookspath=[], runtime_hooks=[], excludes=[], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="BandLab Rescue",
          debug=False, strip=False, upx=False, console=False)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="BandLab Rescue")
if sys.platform == "darwin":
    app = BUNDLE(coll, name="BandLab Rescue.app", icon=None,
                 bundle_identifier="com.bandlabrescue.app")
