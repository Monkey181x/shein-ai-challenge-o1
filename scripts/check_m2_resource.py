"""One-thread B06 resource proof for any statistically qualified source candidate."""

import argparse
import json
from pathlib import Path
import re
import shutil

from audit_submission import audit
from eval_suite import ROOT, write_json
from verify_sandbox import replay
from view_data import make_readonly


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--prepare-only", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z][a-z0-9-]*", args.candidate):
        parser.error("candidate must be a declared model name")
    root = args.out.resolve()
    root.mkdir(parents=True, exist_ok=False)
    code = root / "code"
    for source in audit(ROOT):
        path = code / source.relative_to(ROOT)
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, path)
    config = code / "src/o1/config.py"
    content = re.sub(r'^FINAL_CANDIDATE = "[^"]+"$', f'FINAL_CANDIDATE = "{args.candidate}"',
                     config.read_text(encoding="utf-8"), flags=re.MULTILINE)
    if args.candidate.startswith("light-"):
        content = re.sub(r'^MODEL_VERSION = "[^"]+"$',
                         f'MODEL_VERSION = "m2-{args.candidate}-v1"', content, flags=re.MULTILINE)
    config.write_text(content, encoding="utf-8")
    audit(code)
    make_readonly(code)
    if args.prepare_only:
        print(f"Read-only candidate source: {code}")
        return
    result = replay(ROOT / "data/raw/official", code, ROOT / "data/experiments/m1/Public",
                    root / "B06_101", 101)
    record = {args.candidate: {"passed": result["within_210s_and_2gb"], **result}}
    write_json(root / "resource.json", record)
    print(json.dumps(record, sort_keys=True))
    if not result["within_210s_and_2gb"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
