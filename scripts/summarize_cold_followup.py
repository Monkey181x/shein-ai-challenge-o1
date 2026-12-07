"""Record lightweight-expert comparisons against both approved controls."""

import argparse
import csv
import json
from pathlib import Path
import sys

from eval_suite import ROOT, VAL_VIEWS, write_json

sys.path.insert(0, str(ROOT))
import predict

from shop_bootstrap import interval
from src.o1.experiment import FOLLOWUP_CANDIDATES
from summarize_m2 import acceptance, differences, gate, weighted


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def decisions(path):
    with path.open(encoding="utf-8", newline="") as file:
        return [(row["item_id"], row["decision"]) for row in csv.DictReader(file)]


def compare(candidate, reference):
    by_view = {}
    for metric in ("total", "cold_ndcg_adj", "decision_increment"):
        draws = differences(candidate, reference, metric)
        points = {view: candidate[view][metric] - reference[view][metric] for view in VAL_VIEWS}
        by_view[metric] = {
            "score_cv_delta": weighted(points), "score_cv_delta_ci95": interval(weighted(draws)),
            "views": {view: {"delta": points[view], "ci95": interval(draws[view])} for view in VAL_VIEWS},
        }
    return by_view


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT / "data/experiments/m2/cold-followup")
    parser.add_argument("--original-root", type=Path, default=ROOT / "data/experiments/m2")
    parser.add_argument("--append-ledger", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    before = {v: read(args.original_root / v / "result.json")["experiments"] for v in VAL_VIEWS}
    after = {v: read(root / "approved" / v / "result.json")["experiments"] for v in VAL_VIEWS}
    original = {name: {v: before[v][name] for v in VAL_VIEWS} for name in ("m1", "f3")}
    controls = {name: {v: after[v][name] for v in VAL_VIEWS} for name in ("f5", "lgb-xgb")}
    for v in VAL_VIEWS:
        for name in controls:
            if after[v][name]["submission_sha256"] != before[v][name]["submission_sha256"]:
                raise ValueError(f"Baseline reproduction differs for {v}/{name}")
    records = []
    for name, spec in FOLLOWUP_CANDIDATES.items():
        candidate = {v: after[v][name] for v in VAL_VIEWS}
        against = "lgb-xgb" if spec.xgb else "f5"
        for view in VAL_VIEWS:
            directory = root / "approved" / view
            if decisions(directory / f"{name}.csv") != decisions(directory / f"{against}.csv"):
                raise ValueError(f"Ranking-only expert unexpectedly changed decisions for {name}/{view}")
        path = root / f"resource-{name}" / "resource.json"
        resource = read(path)[name] if path.is_file() else None
        statistical = acceptance(candidate, original["m1"])
        promotion = gate(candidate, original["f3"], resource["passed"] if resource else None)
        record = {
            "experiment": f"m2-followup-{name}", "control": against,
            "status": "diagnostic_only", "resource": resource,
            "score_cv": weighted({v: row["total"] for v, row in candidate.items()}),
            "views": {v: {k: x for k, x in item.items() if k != "bootstrap_draws"} for v, item in candidate.items()},
            "paired_vs_m1": compare(candidate, original["m1"]),
            "paired_vs_unmasked_base": compare(candidate, controls[against]),
            "frozen_promotion_vs_f3": promotion, "acceptance": statistical,
        }
        records.append(record)
        print(f"{name} CV={record['score_cv']:.8f} AC10={statistical['AC10']} AC11={statistical['AC11']} "
              f"failed={','.join(k for k,v in promotion['checks'].items() if v is False)}")
    write_json(root / "summary.json", {"controls_exact": True, "decisions_equal_to_own_control": True,
                                      "entries": records})
    if args.append_ledger:
        with (args.original_root.resolve().parent / "ablation_log.jsonl").open("a", encoding="utf-8") as file:
            for record in records:
                file.write(json.dumps(record, sort_keys=True, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
