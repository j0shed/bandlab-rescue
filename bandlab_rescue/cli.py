"""Command line front door to the same shared core."""
from __future__ import annotations
import argparse, json
from pathlib import Path
from .core import (MANUAL_IMPORT_NOTICE, add_preset_links, build_destination_packages, create_song,
                   extract_preset_links, ingest_file, write_library_index)

def main(argv=None):
    p = argparse.ArgumentParser(prog="bandlab-rescue", description="Automatically download BandLab songs and make local Tunio and DAW packages. Upload to a destination endpoint is not automatic yet; import packages manually.")
    p.add_argument("--library", default=str(Path.home() / "Documents" / "BandLab Rescue"))
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("create", help="Create or open a song rescue folder"); s.add_argument("title")
    s = sub.add_parser("ingest", help="Auto-file export files into a song"); s.add_argument("title"); s.add_argument("files", nargs="+")
    s = sub.add_parser("details", help="Set tempo, key, lyrics, sections, AutoPitch, preset links")
    s.add_argument("title"); s.add_argument("--tempo", type=float); s.add_argument("--key", default="")
    s.add_argument("--signature", default="4/4"); s.add_argument("--lyrics", default="")
    s.add_argument("--section", action="append", default=[], help="bar,name")
    s.add_argument("--autopitch", action="append", default=[], help="track,key,scale,intensity,style")
    s.add_argument("--preset-link", action="append", default=[])
    s = sub.add_parser("package", help="Verify and make all local destination packages for manual import"); s.add_argument("title")
    s = sub.add_parser("verify", help="Verify a song rescue folder"); s.add_argument("title")
    s = sub.add_parser("rescue-all", help="Automatic bulk download and local packaging, opt-in private API, read-only. No destination upload.")
    s.add_argument("--accept-terms-risk", action="store_true",
                   help="Required. BandLab Terms 4.2.7, realistic risk account suspension.")
    s = sub.add_parser("disconnect", help="Delete stored BandLab session")
    args = p.parse_args(argv)
    library = Path(args.library).expanduser()
    if args.cmd in ("rescue-all", "disconnect"):
        from .fast import BandLabClient, rescue_all
        client = BandLabClient()
        if args.cmd == "disconnect":
            client.disconnect(); print("Disconnected.")
        else:
            result = rescue_all(client, library, consent=args.accept_terms_risk,
                                progress=lambda m, f: print(f"{int(f * 100)}% {m}", flush=True))
            print(json.dumps({"songs_total": result.songs_total,
                              "songs_done": result.songs_done,
                              "skipped_verified": result.songs_skipped_verified,
                              "failures": result.failures,
                              "next_step": MANUAL_IMPORT_NOTICE}, indent=2))
        return
    song = create_song(library, args.title)
    if args.cmd == "ingest":
        print(json.dumps([ingest_file(song, Path(f)) for f in args.files], indent=2))
    elif args.cmd == "details":
        song.tempo_bpm, song.key, song.time_signature, song.lyrics = args.tempo, args.key, args.signature, args.lyrics
        song.sections = [{"bar": x.split(",", 1)[0].strip(), "name": x.split(",", 1)[1].strip()} for x in args.section if "," in x]
        song.autopitch = [dict(zip(["track", "key", "scale", "intensity", "style"],
                                   ([v.strip() for v in x.split(",")] + [""] * 5)[:5])) for x in args.autopitch]
        add_preset_links(song, [link for raw in args.preset_link for link in extract_preset_links(raw)] or args.preset_link)
        song.save(); print(song.root)
    elif args.cmd == "package":
        print(json.dumps({"verify": song.verify(),
                          "packages": {k: str(v) for k, v in build_destination_packages(song).items()},
                          "next_step": MANUAL_IMPORT_NOTICE}, indent=2))
    elif args.cmd == "verify":
        print(json.dumps(song.verify(), indent=2))
    else:
        print(song.root)
    write_library_index(library)

if __name__ == "__main__":
    main()
