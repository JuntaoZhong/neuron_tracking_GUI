"""
neurontrack <session.pkl | bundle folder>     open the GUI (imports the pkl first if needed)
neurontrack import <session.pkl> [--out DIR]  only convert the pkl into a bundle
neurontrack export <bundle folder>            write the curated session .pkl (+ JSON / CSV)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


def _resolve_bundle(path: str, reimport: bool = False) -> Path:
    from .importer import import_session
    p = Path(path).expanduser().resolve()
    if p.is_dir():
        return p
    if p.suffix != ".pkl":
        sys.exit(f"neurontrack: {p} is neither a bundle folder nor a .pkl file")
    bundle = p.with_name(p.stem + "_gui")
    if (bundle / "tracks.json").exists() and not reimport:
        print(f"using existing bundle {bundle}")
        return bundle
    print(f"importing {p.name} -> {bundle} ...")
    import_session(p, bundle, overwrite=reimport)
    return bundle


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in ("import", "export", "open", "-h", "--help"):
        argv.insert(0, "open")
    ap = argparse.ArgumentParser(prog="neurontrack", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("open", help="open the GUI")
    o.add_argument("path")
    o.add_argument("--port", type=int, default=8010)
    o.add_argument("--host", default="127.0.0.1")
    o.add_argument("--no-browser", action="store_true")
    i = sub.add_parser("import", help="convert a TrackingSession pkl into a bundle")
    i.add_argument("pkl")
    i.add_argument("--out")
    i.add_argument("--overwrite", action="store_true",
                   help="replace the starting tracks of an existing bundle (journals are kept)")
    e = sub.add_parser("export", help="write curated tracks to JSON/CSV")
    e.add_argument("bundle")
    e.add_argument("--out")
    a = ap.parse_args(argv)

    if a.cmd == "import":
        from .importer import import_session
        out = import_session(a.pkl, a.out, overwrite=a.overwrite)
        print(f"bundle written to {out}")
    elif a.cmd == "export":
        from .export import export_bundle
        r = export_bundle(a.bundle, a.out)
        print("\n".join(f"{k}: {v}" for k, v in r.items() if k in ("pkl", "json", "csv", "report") and v))
        if r["pkl_note"]:
            print(r["pkl_note"])
        if not r["ok"]:
            print("PROBLEMS:\n  " + "\n  ".join(r["problems"]))
            sys.exit(1)
    else:
        from .gui.server import serve
        serve(_resolve_bundle(a.path), host=a.host, port=a.port, open_browser=not a.no_browser)


if __name__ == "__main__":
    main()
