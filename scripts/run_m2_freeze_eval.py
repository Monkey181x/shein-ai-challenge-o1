"""Evaluate frozen light-pair-p85 and pure_weight=1.00 sensitivity across all 4 views."""

import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import sys
from time import monotonic

from eval_suite import ROOT, VAL_VIEWS, load_official, load_view, write_json

sys.path.insert(0, str(ROOT))
import predict

import numpy as np

from run_cold_followup import cold_statistics
from run_m2_view import evidence
from shop_bootstrap import ShopBootstrap, interval
from src.o1.config import FINAL_CANDIDATE, MODEL_VERSION
from src.o1.experiment import Candidate, Experiment, named_candidate
from src.o1.io_utils import read_items
from src.o1.snapshots import SideTables
from summarize_cold_followup import compare, decisions
from summarize_m2 import acceptance, differences, gate, weighted

BASELINE_OFFICIAL = 0.284
LEDGER_PREFIX_BYTES = 185502
LEDGER_PREFIX_SHA256 = "0b973d77daf458066bd3c8a29d5f9f8f9ac30da08b8ef171822c403b0c297dcb"
FROZEN_CANDIDATES = {
    "light-pair-p85": named_candidate("light-pair-p85"),
    "light-pair-p100": Candidate(5, xgb=True, light_expert=True, pure_weight=1.00),
}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def score_cv_stats(trial, m1, f3):
    totals = {v: trial[v]["total"] for v in VAL_VIEWS}
    draws = {v: np.asarray(trial[v]["bootstrap_draws"]["total"]) for v in VAL_VIEWS}
    cv = weighted(totals)
    cv_draws = weighted(draws)
    m1_draws = weighted({v: np.asarray(m1[v]["bootstrap_draws"]["total"]) for v in VAL_VIEWS})
    f3_draws = weighted({v: np.asarray(f3[v]["bootstrap_draws"]["total"]) for v in VAL_VIEWS})
    m1_cv = weighted({v: m1[v]["total"] for v in VAL_VIEWS})
    f3_cv = weighted({v: f3[v]["total"] for v in VAL_VIEWS})
    return {
        "score_cv": cv,
        "score_cv_ci95": interval(cv_draws),
        "vs_official_0284": {"delta": cv - BASELINE_OFFICIAL, "ci95": interval(cv_draws - BASELINE_OFFICIAL)},
        "vs_m1": {"delta": cv - m1_cv, "ci95": interval(cv_draws - m1_draws)},
        "vs_f3": {"delta": cv - f3_cv, "ci95": interval(cv_draws - f3_draws)},
    }


def evaluate_views(out_dir, views_root, official_root, approved_root):
    assert MODEL_VERSION == "m2-light-pair-p85-v1" and FINAL_CANDIDATE == "light-pair-p85"
    p85 = FROZEN_CANDIDATES["light-pair-p85"]
    assert p85.pure_weight == 0.85 and p85.tune_cold is False
    evaluator = load_official(official_root, "evaluate")
    results = {}
    for view in VAL_VIEWS:
        view_out = out_dir / "views" / view
        view_out.mkdir(parents=True, exist_ok=False)
        source = views_root / view
        train = read_items(source / "train.csv", labeled=True)
        test = read_items(source / "test.csv")
        side = SideTables(source)
        truth, items, groups, cold, floor = load_view(evaluator, views_root, view)
        boot = ShopBootstrap(evaluator, truth, items, groups, cold, floor)
        experiment = Experiment(train, test, side, list(FROZEN_CANDIDATES.values()))
        manifest = {"view": view, "experiments": {}}
        approved_dir = approved_root / view
        base_decisions = decisions(approved_dir / "lgb-xgb.csv")
        for name, candidate in FROZEN_CANDIDATES.items():
            start = monotonic()
            outcome = experiment.predict(candidate)
            elapsed = monotonic() - start
            pred = outcome["submission"].reindex(test.index)
            metrics = evidence(name, pred, outcome["diagnostics"], view,
                               (official_root, views_root, view_out, evaluator), boot, elapsed)
            heads = {"expected": outcome["expected"], "light_expert": outcome["light_expected"]}
            metrics["cold_heads"] = cold_statistics(evaluator, truth, cold, outcome["submission"], heads)
            metrics["official_cold_items"] = int(sum(cold.values()))
            if decisions(view_out / f"{name}.csv") != base_decisions:
                raise ValueError(f"Decisions differ from lgb-xgb for {view}/{name}")
            if name == "light-pair-p85":
                prior_sha = sha256((approved_dir / "light-pair-p85.csv").read_bytes()).hexdigest()
                if metrics["submission_sha256"] != prior_sha:
                    raise ValueError(f"Frozen p85 differs from approved archive on {view}")
            manifest["experiments"][name] = metrics
            print(f"{view}/{name} total={metrics['total']:.8f} macro={metrics['macro_ndcg_adj']:.8f} "
                  f"cold={metrics['cold_ndcg_adj']:.8f} dec={metrics['decision_increment']:.8f}", flush=True)
        write_json(view_out / "result.json", manifest)
        results[view] = manifest["experiments"]
    return results


def summarize(out_dir, freeze_views, views_root, m2_root, approved_root):
    orig = {v: read_json(m2_root / v / "result.json")["experiments"] for v in VAL_VIEWS}
    app = {v: read_json(approved_root / v / "result.json")["experiments"] for v in VAL_VIEWS}
    models = {
        "m1": {v: orig[v]["m1"] for v in VAL_VIEWS},
        "f3": {v: orig[v]["f3"] for v in VAL_VIEWS},
        "lgb-xgb": {v: app[v]["lgb-xgb"] for v in VAL_VIEWS},
        "light-pair-p50": {v: app[v]["light-pair-p50"] for v in VAL_VIEWS},
        "light-pair-p85": {v: freeze_views[v]["light-pair-p85"] for v in VAL_VIEWS},
        "light-pair-p100": {v: freeze_views[v]["light-pair-p100"] for v in VAL_VIEWS},
    }
    m1, f3, base = models["m1"], models["f3"], models["lgb-xgb"]
    sensitivity_meta = {
        "lgb-xgb": (0.00, "unmasked_dual_base"),
        "light-pair-p50": (0.50, "b04_prefold_selected"),
        "light-pair-p85": (0.85, "frozen_submission"),
        "light-pair-p100": (1.00, "pure_cold_100_sensitivity"),
    }
    entries = {}
    for name, (pure_w, role) in sensitivity_meta.items():
        trial = models[name]
        cv_block = score_cv_stats(trial, m1, f3)
        vs_m1 = compare(trial, m1)
        vs_base = compare(trial, base)
        ac = acceptance(trial, m1)
        ac11_ruling = {
            "early_views_above_m1": all(trial[v]["total"] > m1[v]["total"] for v in ("Val-B03", "Val-B04")),
            "cold_all_4_views_above_m1": all(trial[v]["cold_ndcg_adj"] > m1[v]["cold_ndcg_adj"] for v in VAL_VIEWS),
            "cold_all_4_views_above_lgb_xgb": all(
                trial[v]["cold_ndcg_adj"] > base[v]["cold_ndcg_adj"] for v in VAL_VIEWS
            ),
            "score_cv_ci95_lower_above_0284": cv_block["vs_official_0284"]["ci95"][0] > 0.0,
            "score_cv_ci95_lower_above_m1": cv_block["vs_m1"]["ci95"][0] > 0.0,
            "cold_cv_paired_ci95_vs_m1": vs_m1["cold_ndcg_adj"]["score_cv_delta_ci95"],
            "cold_cv_paired_ci95_vs_lgb_xgb": vs_base["cold_ndcg_adj"]["score_cv_delta_ci95"],
        }
        entries[name] = {
            "experiment": f"m2-freeze-{name}",
            "model_version": MODEL_VERSION if name == "light-pair-p85" else None,
            "pure_weight": pure_w,
            "other_quadrant_weights": [0.0, 0.0, 0.0] if name == "lgb-xgb" else [0.30, 0.20, 0.15],
            "role": role,
            "status": "frozen" if name == "light-pair-p85" else "diagnostic_only",
            "score_cv": cv_block["score_cv"],
            "score_cv_ci95": cv_block["score_cv_ci95"],
            "score_cv_vs_0284": cv_block["vs_official_0284"],
            "score_cv_vs_m1": cv_block["vs_m1"],
            "score_cv_vs_f3": cv_block["vs_f3"],
            "views": {v: {k: val for k, val in trial[v].items() if k != "bootstrap_draws"} for v in VAL_VIEWS},
            "paired_vs_m1": vs_m1,
            "paired_vs_unmasked_base": vs_base,
            "frozen_promotion_vs_f3": gate(trial, f3, True if name == "light-pair-p85" else None),
            "acceptance": ac,
            "ac11_ruling_checks": ac11_ruling,
        }
    floor = read_json(views_root / "floor/result.json")
    views_meta = read_json(views_root / "views.json")
    ac09 = {
        "floor_decision_increment": floor["decision_increment"],
        "floor_loss_equals_average_loss": floor["average_loss"] == floor["floor_loss"],
        "lag2_integrity": views_meta["lag2_integrity"],
        "passed": floor["decision_increment"] == 0.0 and floor["average_loss"] == floor["floor_loss"],
    }
    summary = {
        "model_version": MODEL_VERSION,
        "final_candidate": FINAL_CANDIDATE,
        "p85_exact_match_with_approved": True,
        "ac09": ac09,
        "references": {
            ref: {
                "score_cv": weighted({v: models[ref][v]["total"] for v in VAL_VIEWS}),
                "views": {v: {k: models[ref][v][k] for k in ("total", "macro_ndcg_adj", "cold_ndcg_adj",
                                                             "decision_increment", "submission_sha256")}
                          for v in VAL_VIEWS},
            } for ref in ("m1", "f3")
        },
        "sensitivity": entries,
    }
    write_json(out_dir / "summary.json", summary)
    return summary


def append_ledger(ledger_path, summary):
    raw = ledger_path.read_bytes()
    if len(raw) != LEDGER_PREFIX_BYTES or sha256(raw).hexdigest() != LEDGER_PREFIX_SHA256:
        raise RuntimeError(f"Unexpected ledger prefix: bytes={len(raw)} sha256={sha256(raw).hexdigest()}")
    with ledger_path.open("a", encoding="utf-8", newline="\n") as file:
        for name in ("light-pair-p100", "light-pair-p85"):
            file.write(json.dumps(summary["sensitivity"][name], sort_keys=True, allow_nan=False) + "\n")
    updated = ledger_path.read_bytes()
    if sha256(updated[:LEDGER_PREFIX_BYTES]).hexdigest() != LEDGER_PREFIX_SHA256:
        raise RuntimeError("Ledger prefix integrity violated after append")
    print(f"LEDGER_APPENDED bytes={len(raw)}->{len(updated)} sha256={sha256(updated).hexdigest()}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "data/experiments/m2/freeze")
    parser.add_argument("--append-ledger", action="store_true")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    views_root = ROOT / "data/experiments/m1"
    official_root = ROOT / "data/raw/official"
    m2_root = ROOT / "data/experiments/m2"
    approved_root = m2_root / "cold-followup/approved"
    freeze_views = evaluate_views(out, views_root, official_root, approved_root)
    summary = summarize(out, freeze_views, views_root, m2_root, approved_root)
    if args.append_ledger:
        append_ledger(ROOT / "data/experiments/ablation_log.jsonl", summary)
    p85 = summary["sensitivity"]["light-pair-p85"]
    p100 = summary["sensitivity"]["light-pair-p100"]
    print(f"SUMMARY p85 Score_CV={p85['score_cv']:.8f} vs0284_ci={p85['score_cv_vs_0284']['ci95']} "
          f"vsM1_ci={p85['score_cv_vs_m1']['ci95']} AC10={p85['acceptance']['AC10']}")
    print(f"SUMMARY p100 Score_CV={p100['score_cv']:.8f} vs0284_ci={p100['score_cv_vs_0284']['ci95']} "
          f"vsM1_ci={p100['score_cv_vs_m1']['ci95']} AC10={p100['acceptance']['AC10']}")


if __name__ == "__main__":
    main()
