import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = (ROOT / "Run BandLab Rescue on Windows.cmd").read_text(encoding="utf-8")
INSTALLER = (ROOT / "packaging" / "Build-Windows-Installer.ps1").read_text(encoding="utf-8")


class WindowsLauncherTests(unittest.TestCase):
    def test_candidate_order_python_first_py_last(self):
        markers = [
            'call :try_python "python"',
            'call :try_python "python3"',
            r"Programs\Python\Python313\python.exe",
            r"Programs\Python\Python312\python.exe",
            r"Programs\Python\Python311\python.exe",
            'call :try_python "py" "-3"',
            'call :try_python "py" ""',
        ]
        positions = [LAUNCHER.index(marker) for marker in markers]
        self.assertEqual(positions, sorted(positions))

    def test_each_candidate_validated_before_selection(self):
        self.assertIn("import sys, tkinter", LAUNCHER)
        self.assertIn("sys.version_info >= (3, 11)", LAUNCHER)
        self.assertIn("Validation exit code", LAUNCHER)
        # Selection happens inside the validation subroutine, only on exit 0.
        self.assertIn("if !CAND_RC! equ 0", LAUNCHER)

    def test_winget_only_after_detection_and_redetects(self):
        first_try = LAUNCHER.index('call :try_python "python"')
        winget = LAUNCHER.index("winget install")
        self.assertLess(first_try, winget)
        self.assertIn('if "%INSTALL_TRIED%"=="1" goto python_failed', LAUNCHER)
        self.assertIn("goto detect_python", LAUNCHER[winget:])
        # Old bug: assuming py after install without rechecking.
        self.assertNotIn('set "PY=py -3"', LAUNCHER)

    def test_clear_error_log(self):
        self.assertIn("bandlab-rescue-launcher.log", LAUNCHER)
        self.assertIn("Error log: %LOG%", LAUNCHER)
        self.assertIn("Trying %CAND_LABEL%", LAUNCHER)

    def test_installer_uses_same_order(self):
        markers = [
            'Exe = "python"',
            'Exe = "python3"',
            r"Python313\python.exe",
            r"Python312\python.exe",
            r"Python311\python.exe",
            'Exe = "py"; PrefixArgs = @("-3")',
        ]
        positions = [INSTALLER.index(marker) for marker in markers]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("bandlab-rescue-build.log", INSTALLER)


if __name__ == "__main__":
    unittest.main()


class EmbeddedSignInOnlyTests(unittest.TestCase):
    def test_no_paste_yourself_sign_in_ui_or_cli(self):
        app = (ROOT / "bandlab_rescue" / "app.py").read_text(encoding="utf-8")
        cli = (ROOT / "bandlab_rescue" / "cli.py").read_text(encoding="utf-8")
        for banned in ("callback_var", "Finish sign-in", "paste your BandLab",
                       "refreshToken cookie value here", "system browser fallback",
                       "webbrowser.open(\"https://www.bandlab.com/login\")"):
            self.assertNotIn(banned, app)
        for banned in ("finish-sign-in", "sign-in-url", "pasted callback"):
            self.assertNotIn(banned, cli)
        self.assertIn("Embedded sign-in only", app)
        self.assertIn("Embedded sign-in component failed", app)
        self.assertIn("run the Windows launcher again", app)

    def test_launcher_stops_on_embedded_component_failure(self):
        self.assertNotIn("browser fallback", LAUNCHER)
        self.assertIn("will not open a browser or paste sign-in fallback", LAUNCHER)
        self.assertIn("Run this launcher again to retry the install automatically", LAUNCHER)
        self.assertIn("FAILED: PySide6 embedded sign-in component unavailable", LAUNCHER)


class ManualDestinationImportTests(unittest.TestCase):
    def test_docs_and_ui_say_destination_upload_is_not_automatic_yet(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        architecture = (ROOT / "ARCHITECTURE.md").read_text(encoding="utf-8")
        app = (ROOT / "bandlab_rescue" / "app.py").read_text(encoding="utf-8")
        cli = (ROOT / "bandlab_rescue" / "cli.py").read_text(encoding="utf-8")
        core = (ROOT / "bandlab_rescue" / "core.py").read_text(encoding="utf-8")
        for text in (readme, architecture, app, cli, core):
            self.assertIn("not automatic yet", text)
        self.assertIn("Rescue All Songs to This Computer", readme)
        self.assertIn("Rescue All Songs to This Computer", app)
        self.assertIn("import each finished package manually", readme)
        self.assertIn("MANUAL_IMPORT_NOTICE", app)
        self.assertIn("MANUAL_IMPORT_NOTICE", cli)
        self.assertNotIn("Rescue All Songs Automatically", readme)
        self.assertNotIn("Rescue All Songs Automatically", app)

    def test_no_destination_upload_endpoint_code(self):
        source = "\n".join(
            (ROOT / "bandlab_rescue" / name).read_text(encoding="utf-8")
            for name in ("app.py", "cli.py", "core.py", "fast.py")
        ).lower()
        for banned in ("tunio upload", "upload_to_tunio", "soundtrap upload",
                       "lalaland upload", "destination endpoint upload"):
            self.assertNotIn(banned, source)
