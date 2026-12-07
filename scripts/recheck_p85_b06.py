"""Replay only the pinned p85 ZIP and B06 view, one sandbox trial at a time."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import threading
from zipfile import ZipFile

from audit_submission import audit
from build_submission_package import package_sources
from eval_suite import ROOT, write_json
from verify_sandbox import replay
from view_data import make_readonly

PIN = "8a7993ece1c9c15bf62aabd5f35ad494e3d82467f35afc526e17c181fcebca02"
OUTPUT_PIN = "c67ccf711f30ae1bdaa53b6385974565b712b3101079649dc693ac0df5dd75fb"
FOLLOWUP = ROOT / "data/experiments/m2/cold-followup"
DATA = ROOT / "data/experiments/m1/Public"
EVALUATION = re.compile(
    r"(?:scripts/)?(?:predict|run_m2_view|run_cold_followup|verify_sandbox|check_m2_resource|"
    r"evaluate_h1|generate_h2_blind|prepare_copilot_evaluation|recheck_p85_b06)\.py(?:\s|$)"
)


def now():
    return datetime.now(timezone.utc).isoformat()


def input_hashes():
    files = sorted(DATA.iterdir())
    if DATA.stat().st_mode & 0o222 or any(
        file.is_symlink() or not file.is_file() or file.stat().st_mode & 0o222 for file in files
    ):
        raise ValueError("Archived B06 input must be a read-only flat directory")
    return {file.name: sha256(file.read_bytes()).hexdigest() for file in files}


class Monitor:
    def __init__(self, log):
        self.log = log
        self.halt = threading.Event()
        self.peers = set()
        self.thread = threading.Thread(target=self.poll, daemon=True)

    def check(self, phase):
        running = subprocess.check_output(["/bin/ps", "-A", "-o", "pid=,ppid=,comm=,args="], text=True)
        entries = [line.strip().split(maxsplit=3) for line in running.splitlines()]
        own = {os.getpid()}
        while True:
            children = own | {int(entry[0]) for entry in entries if len(entry) == 4 and int(entry[1]) in own}
            if children == own:
                break
            own = children
        hits = {int(fields[0]) for fields in entries if len(fields) == 4 and int(fields[0]) not in own
                and ("Python" in fields[2] or "python" in fields[2])
                and (match := EVALUATION.search(fields[3])) and (
                    str(ROOT) in fields[3] or "scripts/" in match[0] or fields[3].endswith("predict.py")
                )}
        self.peers.update(hits)
        with self.log.open("a", encoding="utf-8") as file:
            file.write(json.dumps({"time_utc": now(), "phase": phase, "project_evaluation_pids": sorted(hits)}) + "\n")
        return hits

    def poll(self):
        while not self.halt.wait(5):
            self.check("during")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, choices=(1,), default=1)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    archive = FOLLOWUP / "light_pair_p85_provisional.zip"
    source = FOLLOWUP / "staged-light-pair-p85/code"
    fingerprint = sha256(archive.read_bytes()).hexdigest()
    if fingerprint != PIN:
        raise ValueError("The archived candidate ZIP SHA-256 differs from the original")
    code = out / "code"
    with ZipFile(archive) as zipped:
        names = package_sources(zipped, audit(source), source)
        zipped.extractall(code, members=names)
    make_readonly(code)
    start_hashes = input_hashes()
    monitor = Monitor(out / "project-load.jsonl")
    if monitor.check("before"):
        raise RuntimeError("Project evaluation already active")
    record = {"archive_sha256": fingerprint, "b06_input_sha256": start_hashes, "workers": args.workers,
              "runs": [], "start_utc": now()}
    monitor.thread.start()
    try:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            for seed in (101, 997):
                start = now()
                stats = pool.submit(replay, ROOT / "data/raw/official", code, DATA, out / str(seed), seed).result()
                record["runs"].append({"start_utc": start, "end_utc": now(), **stats})
                write_json(out / "result.json", record)
                print(f"seed={seed} wall={stats['wall_seconds']:.2f}s rss={stats['rss_bytes']} "
                      f"sha256={stats['sha256']}", flush=True)
    finally:
        monitor.halt.set()
        monitor.thread.join()
        monitor.check("after")
    record.update(
        input_unchanged=input_hashes() == start_hashes,
        outputs_match_original=all(run["sha256"] == OUTPUT_PIN for run in record["runs"]),
        no_observed_parallel_project_evaluations=not monitor.peers,
        resource_gate=all(run["within_210s_and_2gb"] for run in record["runs"]),
    )
    write_json(out / "result.json", record)
    if not all(record[key] for key in ("input_unchanged", "outputs_match_original",
                                        "no_observed_parallel_project_evaluations", "resource_gate")):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
