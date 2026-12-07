#!/usr/bin/env python3
"""Export strictly leak-free blind predictions and desensitized profiles for H2 (200 samples)."""

import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.dont_write_bytecode = True

from src.o1.config import FINAL_CANDIDATE, MODEL_VERSION, TIERS, enforce_single_thread

enforce_single_thread()

import numpy as np
from sklearn.model_selection import GroupKFold

from copilot.cases import ALLOW_COST, REJECT_COST, utility
from copilot.evaluation import H2_IDS, h2_inventory
from copilot.evidence import ledgers
from copilot.ledger import canonical, utcnow
from copilot.macro import ENUMS, IDENTIFIER
from export_copilot_cases import CATEGORY_MAP, feature_label, price_band, profile
from src.o1.experiment import Experiment, named_candidate
from src.o1.io_utils import read_items
from src.o1.snapshots import SideTables


MACRO_SNAPSHOT_FIELDS = (
    "source_url", "robots_url", "robots_ok", "robots_sha256",
    "robots_http_status", "source_http_status", "event_time", "fetched_at",
    "excerpt", "content_sha256", "excerpt_sha256", "signal_direction",
    "scope", "query", "failure",
)


def _score_group(raw):
    text = (raw or "").strip()
    if "-" not in text:
        return "评分缺失"
    parts = text.split("-", 1)
    try:
        mid = (float(parts[0]) + float(parts[1])) / 2.0
    except ValueError:
        return "评分缺失"
    if mid >= 4.5:
        return "高评分(4.5及以上)"
    if mid >= 3.5:
        return "中高评分(3.5至4.5)"
    return "低评分(低于3.5)"


def _scale_group(raw, high_label, mid_label, low_label):
    text = (raw or "").strip()
    if len(text) == 3 and text.startswith("b") and text[1:].isdigit():
        bucket = int(text[1:])
        if bucket >= 7:
            return high_label
        if bucket >= 4:
            return mid_label
        return low_label
    return "未知"


def _business_context(row):
    shop_level = (row["shop_level"] or "").strip()
    supplier_layer = (row["supplier_layer"] or "").strip()
    return {
        "shop_level": shop_level if shop_level in {"头部商家", "腰部商家", "尾部商家"} else "未知",
        "supplier_layer": supplier_layer if supplier_layer in {"SKA", "KA", "SMB"} else "未知",
        "shop_score_group": _score_group(row["score_band"]),
        "onsale_scale_group": _scale_group(row["onsale_band"], "大规模在售", "中规模在售", "小规模在售"),
        "follow_scale_group": _scale_group(row["follow_band"], "高关注店铺", "中关注店铺", "低关注店铺"),
        "has_price_ref": (row["has_price_ref"] or "").strip() == "1",
        "is_old_shop": (row["is_old_shop"] or "").strip() == "1",
        "is_fashion_shop": (row["is_fashion_shop"] or "").strip() == "1",
        "is_mid_price_shop": (row["is_mid_price_shop"] or "").strip() == "1",
    }


def _load_macro_map(log_dir):
    _, evidence = ledgers(log_dir)
    records = evidence.records()
    if not records:
        raise ValueError(f"no macro evidence found in {log_dir / 'evidence.jsonl'}")
    by_cate = {}
    for row in records:
        event = row["event"]
        cate = event["query"]["main_cate"]
        by_cate[cate] = (row["sha256"], event)
    return by_cate


def _extract_top5(fitted, experiment, candidate, explain_index):
    positions = experiment.target.design.test.index.get_indexer(explain_index)
    probabilities = fitted["probabilities"][positions]
    margins = fitted["margin"][positions]
    native = fitted["contributions"][:, :, :-1]
    names = fitted["attribution_names"]
    priorities = np.abs(native).sum(axis=1)
    tops = [
        [names[i] for i in sorted(range(len(names)), key=lambda i: (-row[i], names[i]))[:5]]
        for row in priorities
    ]
    effects = experiment.explain_margin(
        candidate, fitted, {name for top in tops for name in top}, explain_index
    )
    kind = (
        "calibrated_model_probability"
        if candidate.temperature and fitted["diagnostics"]["folds"]
        else "uncalibrated_model_probability"
    )
    return probabilities, margins, tops, effects, kind


def export_h2(official, out_dir):
    assert MODEL_VERSION == "m2-light-pair-p85-v1", f"unexpected MODEL_VERSION={MODEL_VERSION}"
    assert FINAL_CANDIDATE == "light-pair-p85", f"unexpected FINAL_CANDIDATE={FINAL_CANDIDATE}"

    t0 = time.monotonic()
    inventory = h2_inventory(official)  # H2-001..H2-200 -> item_id
    alias_by_item = {item: alias for alias, item in inventory.items()}
    h2_item_set = set(alias_by_item)

    macro_by_cate = _load_macro_map(out_dir)

    train = read_items(official / "train.csv", labeled=True)
    side = SideTables(official)
    candidate = named_candidate(FINAL_CANDIDATE)

    with (official / "train.csv").open(encoding="utf-8-sig", newline="") as file:
        shops = {row["item_id"].strip(): row["shop_id"].strip() for row in csv.DictReader(file)}

    whitelist = set(json.loads((ROOT / "data/copilot/m2_feature_labels_v1.json").read_bytes())["labels"])

    results_by_alias = {}
    stratum_diagnostics = {}

    # 1. B01 (50 samples): deterministic 5-fold GroupKFold by shop_id (same-batch holdout, zero shop/item overlap).
    b01 = train.loc[train["batch_index"] == 1].sort_index()
    gkf = GroupKFold(n_splits=5)
    b01_fold_stats = []
    for fold_idx, (tr_idx, va_idx) in enumerate(gkf.split(b01, b01["tier"], b01["shop_id"])):
        fit_rows = b01.iloc[tr_idx].sort_index()
        cohort = b01.iloc[va_idx].drop(columns="tier").sort_index()
        assert set(fit_rows.index).isdisjoint(set(cohort.index)), "B01 item overlap"
        assert set(fit_rows["shop_id"]).isdisjoint(set(cohort["shop_id"])), "B01 shop overlap"
        assert "tier" not in cohort.columns
        fold_h2 = [item for item in cohort.index if item in h2_item_set]
        b01_fold_stats.append({
            "fold": fold_idx,
            "train_rows": int(len(fit_rows)),
            "val_rows": int(len(cohort)),
            "val_h2_rows": int(len(fold_h2)),
            "shop_overlap": 0,
        })
        if not fold_h2:
            continue
        experiment = Experiment(fit_rows, cohort, side, [candidate])
        fitted = experiment.predict(candidate, explain=fold_h2)
        probabilities, margins, tops, effects, kind = _extract_top5(
            fitted, experiment, candidate, fold_h2
        )
        prior_shops = set()  # Strictly no prior batch exists before B01.
        for pos, item in enumerate(fold_h2):
            row = cohort.loc[item]
            alias = alias_by_item[item]
            prof = profile(row, shops[item], prior_shops)
            top = tops[pos]
            attrs = [{"feature": feature_label(name), "margin_delta": float(effects[name][pos])} for name in top]
            probs_dict = dict(zip(TIERS, probabilities[pos].tolist()))
            results_by_alias[alias] = {
                "fit_window": "held_out_same_batch_replay",
                "profile": prof,
                "business_context": _business_context(row),
                "internal_margin": float(margins[pos]),
                "probabilities": probs_dict,
                "probability_kind": kind,
                "utility": utility(probs_dict),
                "attributions": attrs,
            }
    stratum_diagnostics["B01"] = {
        "fit_window": "held_out_same_batch_replay",
        "method": "deterministic_5fold_shop_GroupKFold_disjoint",
        "h2_count": sum(f["val_h2_rows"] for f in b01_fold_stats),
        "folds": b01_fold_stats,
    }

    # 2. B02-B05 (150 samples): strictly prior labeled batches only (batch_index < batch).
    for batch in (2, 3, 4, 5):
        fit_rows = train.loc[train["batch_index"] < batch].sort_index()
        cohort = train.loc[train["batch_index"] == batch].drop(columns="tier").sort_index()
        assert int(fit_rows["batch_index"].max()) < batch, f"temporal leak in B0{batch}"
        assert "tier" not in cohort.columns
        assert set(fit_rows.index).isdisjoint(set(cohort.index))
        batch_h2 = [item for item in cohort.index if item in h2_item_set]
        experiment = Experiment(fit_rows, cohort, side, [candidate])
        fitted = experiment.predict(candidate, explain=batch_h2)
        probabilities, margins, tops, effects, kind = _extract_top5(
            fitted, experiment, candidate, batch_h2
        )
        prior_shops = {shops[item] for item in fit_rows.index}
        stratum_diagnostics[f"B0{batch}"] = {
            "fit_window": "strictly_prior_batch",
            "prior_batches": [f"B0{b}" for b in range(1, batch)],
            "train_rows": int(len(fit_rows)),
            "target_batch_rows": int(len(cohort)),
            "h2_count": int(len(batch_h2)),
            "lgb_weight": float(fitted["diagnostics"]["lgb_weight"]),
            "dense_features": int(fitted["diagnostics"]["dense_features"]),
        }
        for pos, item in enumerate(batch_h2):
            row = cohort.loc[item]
            alias = alias_by_item[item]
            prof = profile(row, shops[item], prior_shops)
            top = tops[pos]
            attrs = [{"feature": feature_label(name), "margin_delta": float(effects[name][pos])} for name in top]
            probs_dict = dict(zip(TIERS, probabilities[pos].tolist()))
            results_by_alias[alias] = {
                "fit_window": "strictly_prior_batch",
                "profile": prof,
                "business_context": _business_context(row),
                "internal_margin": float(margins[pos]),
                "probabilities": probs_dict,
                "probability_kind": kind,
                "utility": utility(probs_dict),
                "attributions": attrs,
            }

    assert set(results_by_alias) == set(H2_IDS), "incomplete H2 prediction export"
    used_labels = {attr["feature"] for entry in results_by_alias.values() for attr in entry["attributions"]}
    assert used_labels <= whitelist, f"labels outside whitelist: {sorted(used_labels - whitelist)}"

    blind_rows = []
    profile_rows = []
    for alias in H2_IDS:
        entry = results_by_alias[alias]
        main_cate = entry["profile"]["category_group"]
        assert main_cate in ENUMS["main_cate"], f"invalid main_cate: {main_cate}"
        macro_sha, macro_event = macro_by_cate[main_cate]
        macro_ref = macro_sha if macro_event["failure"] is None else None
        macro_snapshot = {field: macro_event[field] for field in MACRO_SNAPSHOT_FIELDS}
        blind_rows.append({
            "sample_id": alias,
            "fit_window": entry["fit_window"],
            "main_cate": main_cate,
            "internal_margin": entry["internal_margin"],
            "macro_ref": macro_ref,
        })
        profile_rows.append({
            "sample_id": alias,
            "fit_window": entry["fit_window"],
            "profile": entry["profile"],
            "business_context": entry["business_context"],
            "model": {
                "version": MODEL_VERSION,
                "fit_window": entry["fit_window"],
                "probability_kind": entry["probability_kind"],
                "probabilities": entry["probabilities"],
                "decision_margin": entry["internal_margin"],
                "utility": entry["utility"],
                "attributions": entry["attributions"],
            },
            "macro_ref": macro_ref,
            "macro_snapshot": macro_snapshot,
        })

    blind_packet = {
        "schema": "h2-blind-v1",
        "model_version": MODEL_VERSION,
        "rows": blind_rows,
    }
    profiles_packet = {
        "schema": "h2-blind-profiles-v1",
        "mode": "h2_auto_blind",
        "model_version": MODEL_VERSION,
        "generated_at": utcnow(),
        "sample_count": len(profile_rows),
        "rows": profile_rows,
    }

    blind_bytes = (json.dumps(blind_packet, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    profiles_bytes = (json.dumps(profiles_packet, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    # Zero-leakage audit before writing to disk
    for label, raw in (("blind.json", blind_bytes), ("blind_profiles.json", profiles_bytes)):
        text = raw.decode("utf-8")
        match = IDENTIFIER.search(text)
        if match:
            raise ValueError(f"leakage pattern matched in {label}: {match.group(0)}")
        for forbidden in ("human_verdict", "machine_verdict", "human_note", '"tier"'):
            if forbidden in text:
                raise ValueError(f"forbidden field {forbidden} found in {label}")

    out_dir.mkdir(parents=True, exist_ok=True)
    blind_path = out_dir / "blind.json"
    profiles_path = out_dir / "blind_profiles.json"
    meta_path = out_dir / "export_meta.json"
    for p in (blind_path, profiles_path, meta_path):
        if p.exists():
            raise FileExistsError(f"refusing to overwrite existing sealed/blind artifact: {p}")

    blind_path.write_bytes(blind_bytes)
    profiles_path.write_bytes(profiles_bytes)

    margins_arr = np.array([r["internal_margin"] for r in blind_rows], dtype=float)
    prior_mask = np.array([r["fit_window"] == "strictly_prior_batch" for r in blind_rows], dtype=bool)
    meta = {
        "mode": "h2_auto_blind",
        "model_version": MODEL_VERSION,
        "candidate": FINAL_CANDIDATE,
        "exported_at": utcnow(),
        "elapsed_seconds": round(time.monotonic() - t0, 3),
        "sample_count": len(blind_rows),
        "strictly_prior_batch_count": int(prior_mask.sum()),
        "held_out_same_batch_replay_count": int((~prior_mask).sum()),
        "with_valid_macro_ref_count": int(sum(r["macro_ref"] is not None for r in blind_rows)),
        "blind_sha256": sha256(blind_bytes).hexdigest(),
        "blind_profiles_sha256": sha256(profiles_bytes).hexdigest(),
        "used_attribution_labels_count": len(used_labels),
        "critical_zone_counts_blind_only": {
            "abs_margin_lt_0_15_all": int(np.sum(np.abs(margins_arr) < 0.15)),
            "abs_margin_lt_0_15_prior": int(np.sum((np.abs(margins_arr) < 0.15) & prior_mask)),
            "abs_margin_lt_0_15_b01": int(np.sum((np.abs(margins_arr) < 0.15) & (~prior_mask))),
            "abs_margin_lt_0_65_all": int(np.sum(np.abs(margins_arr) < 0.65)),
            "abs_margin_lt_0_65_prior": int(np.sum((np.abs(margins_arr) < 0.65) & prior_mask)),
            "abs_margin_lt_0_65_b01": int(np.sum((np.abs(margins_arr) < 0.65) & (~prior_mask))),
            "model_allow_all": int(np.sum(margins_arr >= 0)),
            "model_reject_all": int(np.sum(margins_arr < 0)),
        },
        "strata": stratum_diagnostics,
    }
    meta_bytes = (json.dumps(meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    meta_path.write_bytes(meta_bytes)
    print(json.dumps(meta, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--official", type=Path, default=ROOT / "data/raw/official")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "data/copilot/m3_h2")
    args = parser.parse_args()
    export_h2(args.official.resolve(), args.out_dir.resolve())


if __name__ == "__main__":
    main()
