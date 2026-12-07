"""Assemble the promotion ledger from completed M2 view runs and resource checks."""

import argparse
import json
from pathlib import Path
import sys

from eval_suite import ROOT, VAL_VIEWS, write_json

sys.path.insert(0, str(ROOT))
import predict

import numpy as np

from shop_bootstrap import interval
from src.o1.experiment import CANDIDATES


def data(root, names):
    tables = {}
    for view in VAL_VIEWS:
        records = {}
        for result in [root / view / "result.json", *sorted(root.glob(f"*/{view}/result.json"))]:
            if result.is_file():
                records.update(json.loads(result.read_text(encoding="utf-8"))["experiments"])
        tables[view] = {}
        for name in names:
            if name not in records or "total" not in records[name]:
                raise RuntimeError(f"Missing or failed experiment: {view}/{name}")
            tables[view][name] = records[name]
    return tables


def differences(trials, reference, metric):
    return {view: np.asarray(trials[view]["bootstrap_draws"][metric])
            - np.asarray(reference[view]["bootstrap_draws"][metric]) for view in VAL_VIEWS}


def weighted(values):
    return 0.3 * values["Val-Std"] + 0.7 * values["Val-Lag2"]


def gate(candidate, incumbent, runtime):
    totals = {name: values["total"] for name, values in candidate.items()}
    reference = {name: values["total"] for name, values in incumbent.items()}
    cv = weighted(totals) - weighted(reference)
    deltas = differences(candidate, incumbent, "total")
    early = interval((deltas["Val-B03"] + deltas["Val-B04"]) / 2)
    cold_deltas = differences(candidate, incumbent, "cold_ndcg_adj")
    cold_improvements = {
        view: candidate[view]["cold_ndcg_adj"] - incumbent[view]["cold_ndcg_adj"]
        for view in ("Val-Std", "Val-Lag2")
    }
    cv_ci = interval(weighted(deltas))
    criteria = {
        "score_cv_min_delta": cv >= 0.001,
        "lag2_no_degradation": totals["Val-Lag2"] >= reference["Val-Lag2"],
        "cold_no_degradation": all(delta >= 0 for delta in cold_improvements.values()),
        "early_no_significant_degradation": early[2] >= 0,
        "paired_bootstrap_cv_positive": cv_ci[0] > 0,
        "resource_gate": runtime,
    }
    return {"checks": criteria, "score_cv_delta": cv, "score_cv_delta_ci95": cv_ci,
            "early_mean_delta_ci95": early, "cold_deltas": cold_improvements,
            "cold_cv_delta_ci95": interval(weighted(cold_deltas))}


def acceptance(candidate, baseline):
    cold = differences(candidate, baseline, "cold_ndcg_adj")
    cold_lower = interval(weighted(cold))[0]
    main = ("Val-Std", "Val-Lag2")
    return {
        "AC10": all(candidate[view]["interval_95"]["total"][0] > 0.284
                    and candidate[view]["interval_95"]["decision_increment"][0] > 0 for view in main),
        "AC11": all(candidate[view]["total"] > baseline[view]["total"]
                    for view in ("Val-B03", "Val-B04")) and cold_lower > 0,
        "cold_cv_improvement_ci95": interval(weighted(cold)),
        "early_improvement_ci95": {
            view: interval(samples) for view, samples in differences(candidate, baseline, "total").items()
            if view in ("Val-B03", "Val-B04")
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT / "data/experiments/m2")
    parser.add_argument("--resources", type=Path)
    parser.add_argument("--append-ledger", action="store_true")
    parser.add_argument("--names", nargs="+", choices=(*CANDIDATES, "h1-rank-direct"))
    args = parser.parse_args()
    root = args.root.resolve()
    names = args.names or [*CANDIDATES, "h1-rank-direct"]
    tables = data(root, list(dict.fromkeys(["m1", *names])))
    by_model = {name: {view: tables[view][name] for view in VAL_VIEWS}
                for name in dict.fromkeys(["m1", *names])}
    resources = json.loads(args.resources.read_text(encoding="utf-8")) if args.resources else {}
    incumbent = "m1"
    entries = []
    for name in by_model:
        trial = by_model[name]
        summary = {
            "experiment": f"m2-{name}", "score_cv": weighted({v: item["total"] for v, item in trial.items()}),
            "views": {v: {k: x for k, x in item.items() if k != "bootstrap_draws"}
                      for v, item in trial.items()},
            "acceptance_vs_m1": acceptance(trial, by_model["m1"]),
            "reference_experiment": incumbent,
        }
        if name != "m1":
            result = gate(trial, by_model[incumbent], resources.get(name, {}).get("passed"))
            checks = result["checks"]
            qualifies = all(value for key, value in checks.items() if key != "resource_gate")
            summary.update(promotion=result, statistics_qualified=qualifies)
            if name != "h1-rank-direct" and qualifies and checks["resource_gate"] is not False:
                incumbent = name
                summary["status"] = "promoted" if checks["resource_gate"] else "resource_pending"
            else:
                summary["status"] = "diagnostic_only" if name == "h1-rank-direct" else "rejected"
        else:
            summary["status"] = "baseline"
        entries.append(summary)
        print(f"{name} CV={summary['score_cv']:.8f} {summary['status']} vs={summary['reference_experiment']}")
    if "h1-rank-direct" in by_model:
        direct, bayes = by_model["h1-rank-direct"], by_model["calibrated"]
        h1 = {view: {"rank_direct": direct[view]["decision_increment"], "bayes": bayes[view]["decision_increment"],
                     "bayes_minus_direct_ci95": interval(values)}
              for view, values in differences(bayes, direct, "decision_increment").items()}
    else:
        h1 = None
    h1_file = root / "h1-tuned" / "result.json"
    tuned = json.loads(h1_file.read_text(encoding="utf-8")) if h1_file.is_file() else {}
    h1_tuned = {
        view: {name: {key: item[key] for key in ("total", "decision_increment", "bayes_increment",
                                                 "bayes_minus_rank_ci95", "average_loss", "submission_sha256")}
               for name, item in tests.items()} for view, tests in tuned.items()
    }
    target = root / "promotion.json"
    write_json(target, {"provisional_incumbent": incumbent, "entries": entries,
                        "h1_fixed_threshold": h1, "h1_tuned": h1_tuned})
    if args.append_ledger:
        with (root.parent / "ablation_log.jsonl").open("a", encoding="utf-8") as file:
            for summary in entries:
                file.write(json.dumps(summary, sort_keys=True, allow_nan=False) + "\n")
            for name in ("global", "per_category") if h1_tuned else ():
                observation = {"experiment": f"m2-h1-tuned-{name}", "status": "diagnostic_only",
                               "views": {view: tests[name] for view, tests in h1_tuned.items()}}
                file.write(json.dumps(observation, sort_keys=True, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
