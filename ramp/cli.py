"""Command line: python -m ramp export --params presets/default.json --out out/"""
from __future__ import annotations

import argparse
import json
import sys

from .params import RampParams


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="ramp", description="Parametric bedside dog ramp")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ex = sub.add_parser("export", help="Generate 3D, drawings, CNC files and BOM")
    ex.add_argument("--params", help="JSON file with parameters (missing keys use defaults)")
    ex.add_argument("--set", nargs="*", default=[], metavar="KEY=VALUE", help="Override parameters, e.g. width=300")
    ex.add_argument("--out", default="out", help="Output folder")
    ex.add_argument("--no-drawings", action="store_true", help="Skip the PDF drawing set (faster)")
    sub.add_parser("schema", help="Print the parameter schema as JSON")
    args = ap.parse_args(argv)

    if args.cmd == "schema":
        print(json.dumps(RampParams.model_json_schema(), indent=2))
        return 0

    data = {}
    if args.params:
        with open(args.params) as fh:
            data = json.load(fh)
    for kv in args.set:
        k, _, v = kv.partition("=")
        data[k] = json.loads(v) if v[:1].isdigit() or v in ("true", "false") or v[:1] == "-" else v
    params = RampParams(**data)

    from .export import export_all
    from .geometry import DesignError
    try:
        res = export_all(params, args.out, drawings=not args.no_drawings)
    except DesignError as e:
        print("Design error:", *e.errors, sep="\n  ", file=sys.stderr)
        return 2
    d = res.design.derived
    print(f"{params.config_id()}: slope {d.angle_deg:.1f}°, {res.nesting.sheets} sheet(s), {len(res.files)} files")
    for w in d.warnings:
        print("  note:", w)
    print(f"  folder: {res.folder}\n  zip:    {res.zip_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
