"""BandLab Rescue desktop GUI. Tkinter, standard library only.

WSZ-ready theme variables live in THEMES. Clear labels say exactly what
happens. No BandLab password field exists anywhere in this app.
"""
from __future__ import annotations

import json
import threading
import webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .core import (APP_NAME, VERSION, CHECKLIST, FAST_RESCUE_WARNING, MANUAL_IMPORT_NOTICE, Song,
                   DownloadsWatcher, add_preset_links, build_destination_packages,
                   create_song, extract_preset_links, ingest_file, write_library_index)
from .fast import BandLabClient, begin_sign_in, rescue_all

THEMES = {
    "light": {"bg": "#f4f4f5", "surface": "#ffffff", "text": "#18181b", "muted": "#52525b",
              "accent": "#ea580c", "border": "#d4d4d8"},
    "dark": {"bg": "#18181b", "surface": "#27272a", "text": "#fafafa", "muted": "#a1a1aa",
             "accent": "#fb923c", "border": "#3f3f46"},
}

CREDITS = f"""{APP_NAME} {VERSION}

Credits
- Tunio by TFBCode, destination app, not affiliated: https://github.com/TFBCode/Tunio
- BandLab and Cakewalk names belong to their owners. Not affiliated.
- DAWproject format by Bitwig: https://github.com/bitwig/dawproject
- bandlab-mcp by BerkantACUN (MIT), private API research credited:
  https://github.com/BerkantACUN/bandlab-mcp
- LYNX SHARE by Ka1-S (AGPL-3.0, studied only, no code copied),
  LabBand (AGPL-3.0, studied only).
- This app: MIT license. Python standard library only.

Everything stays on this computer. No account with us. No telemetry.
Automatic rescue downloads and packages locally only. Upload to a Tunio
or other destination endpoint is not automatic yet: import each finished
package manually in the destination app.
Never enter a BandLab password into this app. There is no password field.
Fast Rescue is opt-in private API, read-only, own account, human pace.
BandLab Terms 4.2.7 risk: account suspension. Session token stays in
your OS credential store when available.
"""

class RescueApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME} {VERSION}")
        self.geometry("980x720")
        self.theme_name = "dark"
        self.library = Path.home() / "Documents" / "BandLab Rescue"
        self.downloads = Path.home() / "Downloads"
        self.song: Song | None = None
        self.watcher: DownloadsWatcher | None = None
        self.watching = False
        self.client = BandLabClient()
        self.signin_attempt = None
        self.rescuing = False
        self._build()
        self.apply_theme()

    def _build(self):
        top = ttk.Frame(self, padding=10); top.pack(fill="x")
        ttk.Label(top, text="Rescue My BandLab Songs", font=("TkDefaultFont", 18, "bold")).pack(side="left")
        ttk.Label(top, text="Presets and MIDI first, before January 22, 2027. Everything stays on this computer.").pack(side="left", padx=12)
        self.theme_btn = ttk.Button(top, text="☀ Light mode", command=self.toggle_theme)
        self.theme_btn.pack(side="right")

        tabs = ttk.Notebook(self); tabs.pack(fill="both", expand=True, padx=10, pady=10)
        auto = ttk.Frame(tabs, padding=12)
        rescue = ttk.Frame(tabs, padding=12); details = ttk.Frame(tabs, padding=12)
        packages = ttk.Frame(tabs, padding=12); about = ttk.Frame(tabs, padding=12)
        tabs.add(auto, text="Automatic local rescue")
        tabs.add(rescue, text="Manual fallback"); tabs.add(details, text="Song details")
        tabs.add(packages, text="Make local packages"); tabs.add(about, text="About and credits")

        ttk.Label(auto, text="Automatically download and package all my BandLab songs on this computer",
                  font=("TkDefaultFont", 16, "bold")).pack(anchor="w")
        ttk.Label(auto, text=FAST_RESCUE_WARNING, wraplength=900).pack(anchor="w", pady=8)
        self.consent_var = tk.BooleanVar()
        ttk.Checkbutton(auto, text="I understand the Terms and account suspension risk. Use my own account, read-only.",
                        variable=self.consent_var).pack(anchor="w", pady=4)
        ttk.Label(auto, text="Rescue folder").pack(anchor="w", pady=(10, 0))
        self.auto_library_var = tk.StringVar(value=str(self.library))
        row = ttk.Frame(auto); row.pack(fill="x")
        ttk.Entry(row, textvariable=self.auto_library_var).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="Choose rescue folder",
                   command=lambda: self._choose_into(self.auto_library_var)).pack(side="left", padx=6)
        btns = ttk.Frame(auto); btns.pack(anchor="w", pady=12)
        ttk.Button(btns, text="1. Sign in to BandLab", command=self.sign_in).pack(side="left")
        self.rescue_all_btn = ttk.Button(btns, text="2. Rescue All Songs to This Computer",
                                         command=self.rescue_all_clicked)
        self.rescue_all_btn.pack(side="left", padx=8)
        ttk.Button(btns, text="Disconnect BandLab session", command=self.disconnect).pack(side="left")
        ttk.Label(auto, text="Embedded sign-in only. It captures the redirect automatically. "
                             "Nothing to copy or paste.").pack(anchor="w")
        ttk.Label(auto, text=MANUAL_IMPORT_NOTICE, wraplength=900).pack(anchor="w", pady=(8, 0))
        self.progress = ttk.Progressbar(auto, maximum=100)
        self.progress.pack(fill="x", pady=8)
        self.auto_status = tk.Text(auto, height=16, wrap="word")
        self.auto_status.pack(fill="both", expand=True)
        self.auto_log("Signed in session found." if self.client.has_session()
                      else "Not signed in yet. Press Sign in to BandLab.")

        ttk.Label(rescue, text="Rescue folder").grid(row=0, column=0, sticky="w")
        self.library_var = tk.StringVar(value=str(self.library))
        ttk.Entry(rescue, textvariable=self.library_var, width=70).grid(row=0, column=1, sticky="ew")
        ttk.Button(rescue, text="Choose rescue folder", command=self.choose_library).grid(row=0, column=2)
        ttk.Label(rescue, text="Song title").grid(row=1, column=0, sticky="w", pady=6)
        self.title_var = tk.StringVar()
        ttk.Entry(rescue, textvariable=self.title_var, width=70).grid(row=1, column=1, sticky="ew")
        ttk.Button(rescue, text="Create or open song", command=self.open_song).grid(row=1, column=2)
        ttk.Label(rescue, text="Downloads folder to watch").grid(row=2, column=0, sticky="w")
        self.downloads_var = tk.StringVar(value=str(self.downloads))
        ttk.Entry(rescue, textvariable=self.downloads_var, width=70).grid(row=2, column=1, sticky="ew")
        ttk.Button(rescue, text="Choose Downloads folder", command=self.choose_downloads).grid(row=2, column=2)
        btns = ttk.Frame(rescue); btns.grid(row=3, column=0, columnspan=3, sticky="w", pady=10)
        ttk.Button(btns, text="Start watching Downloads and auto-file exports", command=self.start_watch).pack(side="left")
        ttk.Button(btns, text="Stop watching", command=self.stop_watch).pack(side="left", padx=6)
        ttk.Button(btns, text="Add export files manually", command=self.add_files).pack(side="left")
        ttk.Button(btns, text="Open BandLab Library", command=lambda: webbrowser.open("https://www.bandlab.com/library")).pack(side="left", padx=6)
        ttk.Button(btns, text="Fast Rescue warning", command=self.fast_rescue).pack(side="left")

        ttk.Label(rescue, text="Supported mode checklist, one step at a time").grid(row=4, column=0, columnspan=3, sticky="w")
        self.check_vars = {}
        r = 5
        for key, label, help_text in CHECKLIST:
            var = tk.BooleanVar(); self.check_vars[key] = var
            ttk.Checkbutton(rescue, text=label, variable=var, command=self.save_checklist).grid(row=r, column=0, sticky="w")
            ttk.Label(rescue, text=help_text, wraplength=640).grid(row=r, column=1, columnspan=2, sticky="w")
            r += 1
        self.status = tk.Text(rescue, height=9, wrap="word")
        self.status.grid(row=r, column=0, columnspan=3, sticky="nsew", pady=10)
        rescue.columnconfigure(1, weight=1); rescue.rowconfigure(r, weight=1)

        fields = [("Tempo BPM", "tempo"), ("Time signature", "signature"), ("Key", "key")]
        self.detail_vars = {}
        for i, (label, key) in enumerate(fields):
            ttk.Label(details, text=label).grid(row=i, column=0, sticky="w", pady=4)
            var = tk.StringVar(); self.detail_vars[key] = var
            ttk.Entry(details, textvariable=var, width=40).grid(row=i, column=1, sticky="w")
        ttk.Label(details, text="Preset share links, paste many at once").grid(row=3, column=0, sticky="nw", pady=6)
        self.presets_text = tk.Text(details, height=6, width=80); self.presets_text.grid(row=3, column=1)
        ttk.Label(details, text="Lyrics").grid(row=4, column=0, sticky="nw", pady=6)
        self.lyrics_text = tk.Text(details, height=8, width=80); self.lyrics_text.grid(row=4, column=1)
        ttk.Label(details, text="Sections, one per line: bar, name").grid(row=5, column=0, sticky="nw", pady=6)
        self.sections_text = tk.Text(details, height=5, width=80); self.sections_text.grid(row=5, column=1)
        ttk.Label(details, text="AutoPitch, one per line: track, key, scale, intensity, style").grid(row=6, column=0, sticky="nw", pady=6)
        self.autopitch_text = tk.Text(details, height=5, width=80); self.autopitch_text.grid(row=6, column=1)
        ttk.Button(details, text="Save song details", command=self.save_details).grid(row=7, column=1, sticky="w", pady=10)

        ttk.Label(packages, text="Make local destination packages from rescued song", font=("TkDefaultFont", 14, "bold")).pack(anchor="w")
        ttk.Label(packages, text="Tunio ZIP, Soundtrap ZIP, Lalaland ZIP, DAW ZIP with DAWproject, universal rescue ZIP. Verification runs first. " + MANUAL_IMPORT_NOTICE,
                  wraplength=800).pack(anchor="w", pady=6)
        ttk.Button(packages, text="Verify song and make all packages", command=self.make_packages).pack(anchor="w", pady=8)
        ttk.Button(packages, text="Open song folder", command=self.open_folder).pack(anchor="w")
        self.package_status = tk.Text(packages, height=18, wrap="word"); self.package_status.pack(fill="both", expand=True, pady=10)

        about_text = tk.Text(about, wrap="word"); about_text.insert("1.0", CREDITS)
        about_text.configure(state="disabled"); about_text.pack(fill="both", expand=True)

    def log(self, text):
        self.status.insert("end", text + "\n"); self.status.see("end")

    def apply_theme(self):
        t = THEMES[self.theme_name]
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(".", background=t["bg"], foreground=t["text"], fieldbackground=t["surface"],
                        bordercolor=t["border"])
        style.configure("TButton", background=t["surface"], foreground=t["text"], padding=6)
        style.configure("TEntry", fieldbackground=t["surface"], foreground=t["text"])
        self.configure(background=t["bg"])
        self.theme_btn.configure(text="☀ Light mode" if self.theme_name == "dark" else "☾ Dark mode")

    def toggle_theme(self):
        self.theme_name = "light" if self.theme_name == "dark" else "dark"
        self.apply_theme()

    def choose_library(self):
        chosen = filedialog.askdirectory(initialdir=self.library_var.get())
        if chosen: self.library_var.set(chosen)

    def choose_downloads(self):
        chosen = filedialog.askdirectory(initialdir=self.downloads_var.get())
        if chosen: self.downloads_var.set(chosen)

    def require_song(self):
        if not self.song:
            self.open_song()
        return self.song

    def open_song(self):
        title = self.title_var.get().strip()
        if not title:
            messagebox.showinfo(APP_NAME, "Type the song title first."); return None
        self.library = Path(self.library_var.get()).expanduser()
        self.song = create_song(self.library, title)
        write_library_index(self.library)
        self.load_details()
        comp = self.song.completeness()
        self.log(f"Song ready: {self.song.root} ({comp['score_percent']}% complete, missing: {', '.join(comp['missing']) or 'nothing'})")
        return self.song

    def load_details(self):
        if not self.song: return
        self.detail_vars["tempo"].set("" if self.song.tempo_bpm is None else str(self.song.tempo_bpm))
        self.detail_vars["signature"].set(self.song.time_signature)
        self.detail_vars["key"].set(self.song.key)
        for widget, value in [(self.presets_text, "\n".join(self.song.preset_links)),
                              (self.lyrics_text, self.song.lyrics),
                              (self.sections_text, "\n".join(f"{s.get('bar','')}, {s.get('name','')}" for s in self.song.sections)),
                              (self.autopitch_text, "\n".join(", ".join(str(a.get(k, "")) for k in ["track", "key", "scale", "intensity", "style"]) for a in self.song.autopitch))]:
            widget.delete("1.0", "end"); widget.insert("1.0", value)
        for key, var in self.check_vars.items():
            var.set(key in self.song.checklist_done)

    def save_checklist(self):
        if self.song:
            self.song.checklist_done = [k for k, v in self.check_vars.items() if v.get()]
            self.song.save()

    def save_details(self):
        song = self.require_song()
        if not song: return
        tempo = self.detail_vars["tempo"].get().strip()
        song.tempo_bpm = float(tempo) if tempo else None
        song.time_signature = self.detail_vars["signature"].get().strip() or "4/4"
        song.key = self.detail_vars["key"].get().strip()
        song.lyrics = self.lyrics_text.get("1.0", "end").strip()
        song.sections = []
        for line in self.sections_text.get("1.0", "end").splitlines():
            if "," in line:
                bar, name = line.split(",", 1)
                song.sections.append({"bar": bar.strip(), "name": name.strip()})
        song.autopitch = []
        for line in self.autopitch_text.get("1.0", "end").splitlines():
            parts = [p.strip() for p in line.split(",")]
            if any(parts):
                parts += [""] * (5 - len(parts))
                song.autopitch.append(dict(zip(["track", "key", "scale", "intensity", "style"], parts[:5])))
        added = add_preset_links(song, extract_preset_links(self.presets_text.get("1.0", "end")))
        song.save(); write_library_index(Path(self.library_var.get()))
        comp = song.completeness()
        self.log(f"Details saved. {added} new preset links. {comp['score_percent']}% complete, missing: {', '.join(comp['missing']) or 'nothing'}")

    def add_files(self):
        song = self.require_song()
        if not song: return
        for name in filedialog.askopenfilenames(title="Choose BandLab export files"):
            result = ingest_file(song, Path(name))
            self.log(f"Filed {result['kind']}: {', '.join(result['filed'])}")

    def start_watch(self):
        song = self.require_song()
        if not song: return
        self.watcher = DownloadsWatcher(Path(self.downloads_var.get()).expanduser())
        self.watching = True
        self.log("Watching Downloads. Download stems, MIDI, or mixdown from BandLab now. New files auto-file into this song.")
        self.after(1500, self.poll_watch)

    def poll_watch(self):
        if not self.watching or not self.watcher or not self.song:
            return
        for path in self.watcher.poll():
            try:
                result = ingest_file(self.song, path)
                self.log(f"Auto-filed {path.name} as {result['kind']}: {', '.join(result['filed'])}")
            except Exception as exc:
                self.log(f"Could not file {path.name}: {exc}")
        self.after(1500, self.poll_watch)

    def stop_watch(self):
        self.watching = False
        self.client = BandLabClient()
        self.signin_attempt = None
        self.rescuing = False
        self.log("Stopped watching Downloads.")

    def fast_rescue(self):
        messagebox.showwarning("Fast Rescue warning", FAST_RESCUE_WARNING)


    def _choose_into(self, var):
        chosen = filedialog.askdirectory(initialdir=var.get())
        if chosen: var.set(chosen)

    def auto_log(self, text):
        self.auto_status.insert("end", text + "\n"); self.auto_status.see("end")

    def sign_in(self):
        if not self.consent_var.get():
            messagebox.showwarning("Fast Rescue warning", FAST_RESCUE_WARNING + "\n\nTick the consent box first.")
            return
        self.signin_attempt = begin_sign_in()
        # Embedded sign-in is the only route: it intercepts the OAuth
        # callback redirect before BandLab's callback page loads /500.
        # No system-browser route and no token or callback paste UI.
        try:
            from .signin_window import capture_sign_in
            result = capture_sign_in(self.signin_attempt.authorize_url)
        except Exception as exc:
            message = (
                "Embedded BandLab sign-in component could not start.\n\n"
                f"Error: {exc}\n\n"
                "Close BandLab Rescue, then run the Windows launcher again. "
                "The launcher retries installing the embedded sign-in component "
                "automatically. If it still fails, send bandlab-rescue-launcher.log "
                "from the app folder."
            )
            self.auto_log(message.replace("\n\n", " "))
            messagebox.showerror("Embedded sign-in component failed", message)
            return
        if not result:
            self.auto_log("Sign-in window closed before sign-in finished. Press Sign in to BandLab to retry.")
            return
        kind, value = result
        try:
            if kind == "refresh_token":
                where = self.client.connect_with_refresh_token(value)
            else:
                where = self.client.complete_sign_in(self.signin_attempt, value)
        except Exception as exc:
            messagebox.showerror(APP_NAME, str(exc))
            self.auto_log(f"Sign-in failed: {exc}. Press Sign in to BandLab to retry.")
            return
        self.auto_log(f"Signed in. Session stored in {where}. "
                      "Now press Rescue All Songs to This Computer. " + MANUAL_IMPORT_NOTICE)

    def disconnect(self):
        self.client.disconnect()
        self.auto_log("BandLab session disconnected and deleted from this computer.")

    def rescue_all_clicked(self):
        if self.rescuing:
            return
        if not self.consent_var.get():
            messagebox.showwarning("Fast Rescue warning", FAST_RESCUE_WARNING + "\n\nTick the consent box first.")
            return
        if not self.client.has_session():
            messagebox.showinfo(APP_NAME, "Sign in to BandLab first."); return
        self.rescuing = True
        self.rescue_all_btn.configure(state="disabled")
        library = Path(self.auto_library_var.get()).expanduser()

        def progress(msg, frac):
            self.after(0, lambda: (self.progress.configure(value=frac * 100),
                                   self.auto_log(f"{int(frac * 100)}%  {msg}")))

        def work():
            try:
                result = rescue_all(self.client, library, progress=progress, consent=True)
                msg = (f"Finished: {result.songs_done} of {result.songs_total} songs rescued "
                       f"({result.songs_skipped_verified} already verified). "
                       f"Failures: {len(result.failures)}")
                self.after(0, lambda: self.auto_log(msg))
                for failure in result.failures:
                    self.after(0, lambda f=failure: self.auto_log("Failed: " + f))
                self.after(0, lambda: self.auto_log(f"Open rescue folder: {library}"))
                self.after(0, lambda: self.auto_log(MANUAL_IMPORT_NOTICE))
            except Exception as exc:
                self.after(0, lambda: self.auto_log(f"Stopped: {exc}"))
                self.after(0, lambda: messagebox.showerror(APP_NAME, str(exc)))
            finally:
                self.rescuing = False
                self.after(0, lambda: self.rescue_all_btn.configure(state="normal"))

        threading.Thread(target=work, daemon=True).start()

    def make_packages(self):
        song = self.require_song()
        if not song: return
        self.save_details()
        report = song.verify()
        packages = build_destination_packages(song)
        write_library_index(Path(self.library_var.get()))
        lines = [f"Verification: {'OK' if report['ok'] else 'PROBLEMS'}",
                 f"Completeness: {report['score_percent']}%  Missing: {', '.join(report['missing']) or 'nothing'}",
                 f"Stems: {report['stem_count']}  MIDI: {report['midi_count']}"]
        lines += [f"Problem: {p}" for p in report["problems"]]
        lines += [f"Warning: {w}" for w in report["warnings"]]
        lines += ["", "Packages made:"] + [f"{name}: {path}" for name, path in packages.items()]
        lines += ["", MANUAL_IMPORT_NOTICE, "Manual Tunio import: Bring a song from BandLab > choose Tunio ZIP > confirm tempo from notes.txt > paste preset links in My presets > set AutoPitch > paste lyrics."]
        self.package_status.delete("1.0", "end"); self.package_status.insert("1.0", "\n".join(lines))

    def open_folder(self):
        song = self.require_song()
        if song:
            webbrowser.open(song.root.as_uri())

def main():
    RescueApp().mainloop()

if __name__ == "__main__":
    main()
