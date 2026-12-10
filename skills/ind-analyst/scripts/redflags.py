#!/usr/bin/env python3
"""Forensic red-flag audit: pledge, promoter selling, cash conversion, leverage, auditor, valuation.

  python redflags.py --input trader/cache/fundamentals_RELIANCE.json     (one object or a list)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from shared import research  # noqa: E402
from shared.india_constants import constants_meta  # noqa: E402
from shared.workspace import output_path, read_json, write_json  # noqa: E402


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--input", required=True)
    p.add_argument("--no-write", action="store_true")
    a = p.parse_args(argv)
    data = read_json(a.input, None)
    if data is None:
        print(f"error: no such file {a.input}", file=sys.stderr)
        return 2
    items = data if isinstance(data, list) else [data]
    results = [research.red_flags(f) for f in items]
    out = {"results": results, **constants_meta()}
    if not a.no_write:
        prev = read_json(output_path("analysis"), {"results": []})
        keep = [r for r in prev.get("results", []) if r["symbol"] not in {x["symbol"] for x in results}]
        write_json(output_path("analysis"), {"results": keep + results, **constants_meta()})
    print(json.dumps(out, indent=2))
    return 1 if any(r["verdict"] == "avoid" for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
