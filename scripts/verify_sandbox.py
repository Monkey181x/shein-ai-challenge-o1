#!/usr/bin/env python3
"""Kernel-enforced macOS clean-room replay for B05/B06."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
from zipfile import ZipFile

from audit_submission import audit
from build_submission_package import package_sources
from eval_suite import ROOT, write_json
from sandbox_fixtures import by_id, create_b07, create_future, create_shuffle
from view_data import make_readonly

MAC_SANDBOX = Path("/usr/bin/sandbox-exec")
SEEDS = (101, 997)
VIEWS = {"Val-Std": "B05", "Public": "B06"}
RSS_LIMIT = 2_000_000_000
TIME_LIMIT = 210
PROBE = """
import errno, os, socket, sys
from pathlib import Path

output, checkout, data, entry, port = sys.argv[1:]
allowed_errors = {errno.EPERM, errno.EACCES}

def denied(name, operation):
    try:
        operation()
    except OSError as exc:
        if exc.errno not in allowed_errors:
            raise
        print(f"{name}=denied(errno={exc.errno})")
    else:
        raise RuntimeError(f"{name} unexpectedly allowed")

with socket.socket() as client:
    client.settimeout(3)
    denied("network_tcp_live_loopback", lambda: client.connect(("127.0.0.1", int(port))))
denied("outside_view_read", lambda: Path(checkout).read_bytes())
denied("outside_out_write", lambda: Path(checkout).write_bytes(b"probe"))
denied("data_write", lambda: Path(data).open("a"))
denied("code_write", lambda: Path(entry).open("a"))
with Path(data).open("rb"), Path(entry).open("rb"), Path(output).open("r+"):
    print("data_read=allowed; code_read=allowed; out_write=allowed")
print(f"PYTHONHASHSEED={os.environ['PYTHONHASHSEED']}; randomized={sys.flags.hash_randomization}")
"""


def sandbox_profile(path, code, data, output):
    # Runtime files are required for the host interpreter and linked libraries.
    runtime = ("/System", "/usr", "/Library/Apple", "/Applications/Xcode.app", "/dev",
               "/private/var/db/dyld", "/opt/homebrew/Cellar/libomp", "/opt/homebrew/opt/libomp",
               str(Path(sys.prefix).resolve()))
    rules = ["(version 1)", "(allow default)", "(deny network*)",
             "(deny file-read-data)", '(allow file-read-data (literal "/"))',
             "(deny file-write*)"]
    for allowed in (*runtime, str(code), str(data)):
        rules.append(f"(allow file-read-data (subpath {json.dumps(allowed, ensure_ascii=False)}))")
    target = json.dumps(str(output), ensure_ascii=False)
    rules += [f"(allow file-read-data (literal {target}))", f"(allow file-write* (literal {target}))"]
    path.write_text("\n".join(rules) + "\n", encoding="utf-8")


def run(command, log, **kwargs):
    with log.open("w", encoding="utf-8") as stream:
        proc = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT,
                              check=False, **kwargs)
        stream.write(f"\nexit={proc.returncode}\n")
    if proc.returncode:
        raise RuntimeError(f"Exit {proc.returncode}; see {log}")


def submission_check(output, data):
    raw = output.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf") or b"\r" in raw or not raw.endswith(b"\n"):
        raise ValueError("Expected UTF-8 without BOM and LF terminators")
    with output.open(encoding="utf-8", newline="") as file, (
        data / "test.csv"
    ).open(encoding="utf-8-sig", newline="") as items:
        predictions = csv.DictReader(file)
        rows = list(predictions)
        if predictions.fieldnames != ["item_id", "score", "decision"]:
            raise ValueError("Unexpected output columns")
        if [row["item_id"] for row in rows] != [row["item_id"] for row in csv.DictReader(items)]:
            raise ValueError("Output must follow the input item_id order")
        if any(not re.fullmatch(r"(?:0\.[0-9]{8}|1\.00000000)", row["score"]) for row in rows):
            raise ValueError("Unexpected score format")
    return len(rows), sha256(raw).hexdigest()


def replay(official, code, data, results, seed):
    results.mkdir(parents=True)
    out = results / "submission.csv"
    out.touch(exist_ok=False)
    denied = results / "denied-control.txt"
    denied.write_text("expected unchanged\n", encoding="utf-8")
    profile = results / "sandbox.sb"
    sandbox_profile(profile, code, data, out)
    env = {"PATH": "/usr/bin:/bin", "PYTHONHASHSEED": str(seed),
           "PYTHONNOUSERSITE": "1", "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    command = [str(MAC_SANDBOX), "-f", str(profile), sys.executable, "-B"]
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        address = listener.getsockname()
        with socket.create_connection(address, timeout=3), listener.accept()[0]:
            pass
        run(command + ["-c", PROBE, str(out), str(denied), str(data / "train.csv"),
                       str(code / "predict.py"), str(address[1])],
            results / "probe.log", env=env, cwd=code)
    run(["/usr/bin/time", "-l", *command, str(code / "predict.py"), "--data-dir",
         str(data), "--out", str(out)], results / "predict-time.log", env=env, cwd=code)
    run([sys.executable, "-B", str(official / "validate_submission.py"), "--pred", str(out),
         "--items", str(data / "test.csv")], results / "official-validator.log")
    timing = (results / "predict-time.log").read_text(encoding="utf-8")
    real, user, system = map(float, re.search(
        r"([0-9.]+) real\s+([0-9.]+) user\s+([0-9.]+) sys", timing).groups())
    rss = int(re.search(r"(\d+)\s+maximum resident set size", timing)[1])
    rows, digest = submission_check(out, data)
    with out.open(encoding="utf-8", newline="") as file:
        release_count = sum(row["decision"] == "放行" for row in csv.DictReader(file))
    return {"seed": seed, "rows": rows, "sha256": digest, "wall_seconds": real,
            "user_cpu_seconds": user, "system_cpu_seconds": system, "rss_bytes": rss,
            "release_count": release_count, "release_rate": release_count / rows,
            "target_150s": real <= 150, "within_210s_and_2gb": real <= TIME_LIMIT and rss <= RSS_LIMIT}


def perturbations(official, code, views, out, references, pool):
    result = {}
    reference = out / "B05" / "101" / "submission.csv"
    trials = (("B05-shuffle", create_shuffle, "Val-Std"), ("B05-future", create_future, "Val-Std"),
              ("B07-synthetic", create_b07, "Public"))
    replays = []
    for name, create, source in trials:
        fixture = out / "fixtures" / name
        create(views / source, fixture)
        destination = out / name / "101"
        replays.append((name, destination, pool.submit(replay, official, code, fixture, destination, 101)))
    for name, destination, job in replays:
        stats = job.result()
        if name == "B05-shuffle":
            stats["equal_aligned"] = by_id(reference) == by_id(destination / "submission.csv")
        if name == "B05-future":
            stats["equal_aligned"] = references["B05"]["runs"][0]["sha256"] == stats["sha256"]
        result[name] = stats
        write_json(out / "perturbations.json", result)
        if stats.get("equal_aligned") is False or not stats["within_210s_and_2gb"]:
            raise RuntimeError(f"Net-room perturbation gate failed for {name}")
        print(f"{name} wall={stats['wall_seconds']:.2f}s rss={stats['rss_bytes']} sha256={stats['sha256']}",
              flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--official", type=Path, default=ROOT / "data/raw/official")
    parser.add_argument("--views", type=Path, default=ROOT / "data/experiments/m1")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "data/experiments/m1/sandbox")
    parser.add_argument("--archive", type=Path, help="Verify and replay independently from the submitted ZIP")
    parser.add_argument("--source-root", type=Path, default=ROOT, help="Audited source for the test variant")
    parser.add_argument("--advanced", action="store_true", help="Also replay shuffle, future and synthetic B07")
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=1,
                        help="Run this many independent sandbox trials at once")
    args = parser.parse_args()
    out, official, views = args.out_dir.resolve(), args.official.resolve(), args.views.resolve()
    out.mkdir(parents=True, exist_ok=False)
    source_root = args.source_root.resolve()
    sources = audit(source_root)
    (out / "ast.log").write_text(
        "\n".join(str(path.relative_to(source_root)) for path in sources) + "\nAST passed\nexit=0\n",
        encoding="utf-8",
    )
    if not MAC_SANDBOX.is_file() or sys.platform != "darwin":
        raise SystemExit("macOS sandbox-exec is required for kernel-enforced replay")
    code = out / "code"
    if args.archive:
        with ZipFile(args.archive) as archive:
            names = package_sources(archive, sources, source_root)
            archive.extractall(code, members=names)
        (out / "package.sha256").write_text(sha256(args.archive.read_bytes()).hexdigest() + "\n",
                                            encoding="utf-8")
    else:
        for source in sources:
            dest = code / source.relative_to(source_root)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, dest)
    make_readonly(code)
    result, jobs = {}, {}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for name, view in VIEWS.items():
            data = views / name
            if any(path.is_symlink() or path.stat().st_mode & 0o222
                   for path in (data, *data.rglob("*"))):
                raise ValueError(f"{name} must be read-only and symlink-free")
            jobs[view] = [pool.submit(replay, official, code, data, out / view / str(seed), seed)
                          for seed in SEEDS]
        for view, pending in jobs.items():
            trials = [job.result() for job in pending]
            result[view] = {"runs": trials, "sha256_match": trials[0]["sha256"] == trials[1]["sha256"]}
            write_json(out / "result.json", result)
            for trial in trials:
                print(f"{view} seed={trial['seed']} wall={trial['wall_seconds']:.2f}s "
                      f"rss={trial['rss_bytes']} bytes sha256={trial['sha256']}", flush=True)
        if any(not item["sha256_match"] or not all(t["within_210s_and_2gb"] for t in item["runs"])
               for item in result.values()):
            raise SystemExit("Determinism or resource gate failed")
        if args.advanced:
            perturbations(official, code, views, out, result, pool)


if __name__ == "__main__":
    main()
