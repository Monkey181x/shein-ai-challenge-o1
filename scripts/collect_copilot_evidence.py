#!/usr/bin/env python3
"""Collect a public macro entry or verify and index the local Copilot logs."""

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from copilot.cases import BUNDLES, Cases
from copilot.evidence import ledgers, verify
from copilot.macro import ENUMS, PROBES, SOURCES, collect


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--log-dir", type=Path, required=True)
    parser.add_argument("--bundle", choices=BUNDLES, default=BUNDLES[0])
    commands = parser.add_subparsers(dest="command", required=True)
    grab = commands.add_parser("collect")
    grab.add_argument("--source", choices=tuple(SOURCES) + tuple(PROBES), default="gov")
    grab.add_argument("--offline", action="store_true")
    for key, values in ENUMS.items():
        default = "中国大陆" if key == "region" else values[0]
        grab.add_argument("--" + key.replace("_", "-"), choices=values, default=default)
    commands.add_parser("verify")
    index = commands.add_parser("index")
    index.add_argument("--out", type=Path)
    args = parser.parse_args()
    audit, evidence = ledgers(args.log_dir)
    try:
        if args.command == "collect":
            start = time.monotonic()
            row = collect({field: getattr(args, field) for field in ENUMS}, args.source, offline=args.offline)
            elapsed = round(time.monotonic() - start, 3)
            ref = evidence.append(row)
            result = {"sha256": ref, "seconds": elapsed, **{k: v for k, v in row.items() if k != "robots_body"}}
        else:
            cases = Cases(args.data_dir, args.bundle)
            result = verify(cases, audit, evidence)
            if args.command == "index":
                fields = ("source_url", "robots_url", "robots_ok", "robots_http_status", "source_http_status",
                          "event_time", "fetched_at", "excerpt", "content_sha256", "excerpt_sha256",
                          "signal_direction", "scope", "query", "failure")
                result["macro_index"] = [
                    {"seq": row["seq"], "sha256": row["sha256"], **{k: row["event"][k] for k in fields}}
                    for row in evidence.records()
                ]
                if args.out is not None:
                    fd = os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(fd, "w", encoding="utf-8") as stream:
                        json.dump(result, stream, ensure_ascii=False, indent=2)
                        stream.write("\n")
                    return 0
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError, TypeError, KeyError):
        print("证据采集或校验未完成。请核对本地输入和日志。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
