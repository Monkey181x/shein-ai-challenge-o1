"""Run every declared M2 ablation on one official view and preserve raw evidence."""

import argparse
from hashlib import sha256
from pathlib import Path
import sys
import time

from eval_suite import ROOT, VAL_VIEWS, load_official, load_view, score_submission, write_json

sys.path.insert(0, str(ROOT))
import predict

import numpy as np

from shop_bootstrap import REPLICATES, interval, ShopBootstrap
from src.o1.experiment import CANDIDATES, Experiment
from src.o1.io_utils import read_items, write_submission
from src.o1.snapshots import SideTables
from view_data import run_logged


def evidence(name, submission, diagnostics, view, roots, bootstrap, seconds):
    official, work, out, evaluator = roots
    dest = out / f"{name}.csv"
    write_submission(dest, submission)
    run_logged([sys.executable, "-B", str(official / "validate_submission.py"),
                "--pred", str(dest), "--items", str(work / view / "test.csv")],
               out / f"{name}.validate.log")
    actual = score_submission(official, evaluator, work, view, dest, out / f"{name}.official.log")
    # Use submitted precision for exact replicate ranking and tie handling.
    normalized = submission.copy()
    normalized["score"] = normalized["score"].map(lambda score: float(f"{score:.8f}"))
    replicates = bootstrap.evaluate(normalized)
    return {**actual, "diagnostics": diagnostics, "marginal_fit_seconds": seconds,
            "shop_bootstrap_replicates": REPLICATES, "interval_95": {
                name: interval(values) for name, values in replicates.items()
            }, "bootstrap_draws": replicates,
            "release_rate": float(submission["decision"].eq("放行").mean())}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("view", choices=VAL_VIEWS)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--work-dir", type=Path, default=ROOT / "data/experiments/m1")
    p.add_argument("--official", type=Path, default=ROOT / "data/raw/official")
    p.add_argument("--only", nargs="+", choices=tuple(CANDIDATES))
    args = p.parse_args()
    work, official, out = args.work_dir.resolve(), args.official.resolve(), args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    evaluator = load_official(official, "evaluate")
    truth, items, groups, cold, floor = load_view(evaluator, work, args.view)
    boot = ShopBootstrap(evaluator, truth, items, groups, cold, floor)
    source = work / args.view
    train = read_items(source / "train.csv", labeled=True)
    test = read_items(source / "test.csv")
    side = SideTables(source)
    names = args.only or tuple(CANDIDATES)
    start = time.monotonic()
    experiment = Experiment(train, test, side, [CANDIDATES[name] for name in names])
    manifest = {"view": args.view, "prep_seconds": time.monotonic() - start,
                "experiments": {}}
    for name in names:
        try:
            start = time.monotonic()
            fit = experiment.predict(CANDIDATES[name])
            seconds = time.monotonic() - start
            pred = fit["submission"].reindex(test.index)
            manifest["experiments"][name] = evidence(
                name, pred, fit["diagnostics"], args.view, (official, work, out, evaluator),
                boot, seconds,
            )
            print(f"{args.view}/{name}: {manifest['experiments'][name]['total']:.8f} seconds={seconds:.2f}",
                  flush=True)
            if name == "calibrated":
                alternate = pred.copy()
                alternate["decision"] = np.where(alternate["score"] >= 0.5, "放行", "驳回")
                manifest["experiments"]["h1-rank-direct"] = evidence(
                    "h1-rank-direct", alternate, {"decision_threshold": 0.5}, args.view,
                    (official, work, out, evaluator), boot, 0,
                )
        except (OSError, ValueError, RuntimeError) as error:
            manifest["experiments"][name] = {"status": "execution_failed", "type": type(error).__name__}
            write_json(out / "result.json", manifest)
            raise
        write_json(out / "result.json", manifest)
    print(f"sha256={sha256((out / 'result.json').read_bytes()).hexdigest()}", flush=True)


if __name__ == "__main__":
    main()
