#!/usr/bin/env python3
"""Comprehensive post-seal H2 evaluation: official h2-evaluate cross-check, 3+ arms, strata & shop-clustered bootstrap."""

import argparse
import csv
from hashlib import sha256
import json
import math
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True

import numpy as np

from copilot.cases import ALLOW_COST, REJECT_COST, TIERS, Cases
from copilot.evaluation import (
    BOOTSTRAP_REPLICATES,
    H2_IDS,
    H2_SEED,
    approve_release,
    h2_inventory,
    h2_predictions,
    h2_result,
    h2_truth,
    prediction_binding,
    validate_seal,
)
from copilot.evidence import DIRECTIONS, ledgers
from copilot.ledger import utcnow
from copilot.macro import IDENTIFIER
from copilot.review import MACRO_NUDGE, decision


ALLOW_MAP = dict(zip(TIERS, ALLOW_COST))
REJECT_MAP = dict(zip(TIERS, REJECT_COST))


def _item_cost(tier, dec):
    return ALLOW_MAP[tier] if dec == "放行" else REJECT_MAP[tier]


def _arm_metrics(records, arm_key):
    n = len(records)
    costs = [_item_cost(r["tier"], r[arm_key]) for r in records]
    total_cost = int(sum(costs))
    mean_cost = total_cost / n
    allow_count = sum(r[arm_key] == "放行" for r in records)
    reject_count = n - allow_count
    tier_conf = {
        t: {
            "放行": sum(r["tier"] == t and r[arm_key] == "放行" for r in records),
            "驳回": sum(r["tier"] == t and r[arm_key] == "驳回" for r in records),
        }
        for t in TIERS
    }
    c_fa = tier_conf["C"]["放行"]
    d_fa = tier_conf["D"]["放行"]
    cd_fa = c_fa + d_fa
    cd_total = sum(r["tier"] in ("C", "D") for r in records)
    s_saved = tier_conf["S"]["放行"]
    a_saved = tier_conf["A"]["放行"]
    sa_saved = s_saved + a_saved
    sa_total = sum(r["tier"] in ("S", "A") for r in records)
    sa_missed = sa_total - sa_saved
    return {
        "n": n,
        "unique_shops": len({r["shop_id"] for r in records}),
        "total_cost": total_cost,
        "mean_cost": round(mean_cost, 6),
        "allow_count": allow_count,
        "reject_count": reject_count,
        "release_rate": round(allow_count / n, 6),
        "cd_false_allow": cd_fa,
        "c_false_allow": c_fa,
        "d_false_allow": d_fa,
        "cd_total": cd_total,
        "cd_false_allow_rate": round(cd_fa / cd_total, 6) if cd_total else None,
        "sa_saved": sa_saved,
        "s_saved": s_saved,
        "a_saved": a_saved,
        "sa_missed": sa_missed,
        "sa_total": sa_total,
        "sa_recall": round(sa_saved / sa_total, 6) if sa_total else None,
        "tier_confusion": tier_conf,
    }


def _decision_changes(records, base_key, target_key):
    counts = {d: 0 for d in DIRECTIONS}
    for r in records:
        if r[base_key] != r[target_key]:
            counts[f"{r[base_key]}→{r[target_key]}"] += 1
    return {
        **counts,
        "total_changes": sum(counts.values()),
    }


def _shop_bootstrap_contrast(records, arm_a, arm_b, seed=H2_SEED, replicates=BOOTSTRAP_REPLICATES):
    """Shop-clustered paired bootstrap for cost(arm_a) - cost(arm_b). Positive => arm_b saves cost."""
    n = len(records)
    shops = sorted({r["shop_id"] for r in records})
    shop_index = {s: idx for idx, s in enumerate(shops)}
    g = len(shops)

    n_per_shop = np.zeros(g, dtype=np.float64)
    cost_a_per_shop = np.zeros(g, dtype=np.float64)
    cost_b_per_shop = np.zeros(g, dtype=np.float64)
    diff_per_shop = np.zeros(g, dtype=np.float64)

    for r in records:
        idx = shop_index[r["shop_id"]]
        ca = _item_cost(r["tier"], r[arm_a])
        cb = _item_cost(r["tier"], r[arm_b])
        n_per_shop[idx] += 1.0
        cost_a_per_shop[idx] += ca
        cost_b_per_shop[idx] += cb
        diff_per_shop[idx] += (ca - cb)

    obs_total_diff = float(diff_per_shop.sum())
    obs_mean_diff = obs_total_diff / n

    rng = np.random.default_rng(seed)
    counts = rng.multinomial(g, np.full(g, 1.0 / g), size=replicates)
    boot_n = counts @ n_per_shop
    boot_total_diff = counts @ diff_per_shop
    boot_mean_diff = boot_total_diff / boot_n

    mean_lo, mean_med, mean_hi = [float(v) for v in np.quantile(boot_mean_diff, [0.025, 0.5, 0.975])]
    tot_lo, tot_med, tot_hi = [float(v) for v in np.quantile(boot_total_diff, [0.025, 0.5, 0.975])]

    # Also compute item-level paired bootstrap (exact h2_result seed=42, random.Random)
    paired = [_item_cost(r["tier"], r[arm_a]) - _item_cost(r["tier"], r[arm_b]) for r in records]
    rnd = random.Random(seed)
    item_means = sorted(sum(rnd.choices(paired, k=n)) / n for _ in range(replicates))
    item_ci = [item_means[int((replicates - 1) * q)] for q in (0.025, 0.975)]

    return {
        "contrast": f"cost({arm_a}) - cost({arm_b})",
        "n": n,
        "unique_shops": g,
        "replicates": replicates,
        "seed": seed,
        "mean_cost_reduction": round(obs_mean_diff, 6),
        "total_cost_reduction": int(round(obs_total_diff)),
        "shop_bootstrap_95_mean": [round(mean_lo, 6), round(mean_hi, 6)],
        "shop_bootstrap_median_mean": round(mean_med, 6),
        "shop_bootstrap_95_total": [round(tot_lo, 3), round(tot_hi, 3)],
        "item_bootstrap_95_mean": [round(item_ci[0], 6), round(item_ci[1], 6)],
        "shop_ci_strictly_positive": bool(obs_mean_diff > 0 and mean_lo > 0),
        "shop_ci_strictly_negative": bool(obs_mean_diff < 0 and mean_hi < 0),
        "decision_changes_a_to_b": _decision_changes(records, arm_a, arm_b),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--h2-dir", type=Path, default=ROOT / "data/copilot/m3_h2")
    parser.add_argument("--freeze-record", type=Path, default=ROOT / "data/copilot/m2_freeze.json")
    parser.add_argument("--bundle", default="replay_bundle_v1.json")
    args = parser.parse_args()

    h2_dir = args.h2_dir.resolve()
    data_dir = args.data_dir.resolve()
    freeze_path = args.freeze_record.resolve()

    # 1. Verify frozen release, blind predictions, seal, and evidence ledger
    cases = Cases(data_dir, args.bundle, load_history=False)
    release = approve_release(cases, freeze_path)
    _, evidence = ledgers(h2_dir)
    evidence_rows = {row["sha256"]: row["event"] for row in evidence.records()}

    blind_raw = (h2_dir / "blind.json").read_bytes()
    seal_raw = (h2_dir / "seal.json").read_bytes()
    freeze_raw = freeze_path.read_bytes()

    blind_rows = h2_predictions(json.loads(blind_raw), release["model_version"], evidence_rows)
    binding = prediction_binding(blind_raw, freeze_raw, blind_rows)
    seal = json.loads(seal_raw)
    validate_seal(seal, binding)

    # 2. Load real qwen-plus blind judgments (must be h2_auto_blind and 200/200)
    llm_raw = (h2_dir / "llm_blind_results.json").read_bytes()
    llm_packet = json.loads(llm_raw)
    assert llm_packet["mode"] == "h2_auto_blind"
    assert llm_packet["predictions_sha256"] == seal["predictions_sha256"]
    assert llm_packet["freeze_record_sha256"] == seal["freeze_record_sha256"]
    llm_by_id = {r["sample_id"]: r for r in llm_packet["rows"]}
    assert set(llm_by_id) == set(H2_IDS)
    assert all(r["status"] == "ok" and r["decision"] in ("放行", "驳回") for r in llm_by_id.values())

    # 3. Join official truth & shop_id in memory ONLY (never persisted per-item!)
    official = cases.official
    inventory = h2_inventory(official)
    truth = h2_truth(official)
    official_h2_res = h2_result(blind_rows, truth, evidence_rows)

    with (official / "train.csv").open(encoding="utf-8-sig", newline="") as f:
        item_to_shop = {row["item_id"].strip(): row["shop_id"].strip() for row in csv.DictReader(f)}

    records = []
    macro_dir_match = 0
    for alias in H2_IDS:
        brow = blind_rows[alias]
        lrow = llm_by_id[alias]
        tier, batch = truth[alias]
        shop_id = item_to_shop[inventory[alias]]
        u = float(brow["internal_margin"])
        macro_event = evidence_rows.get(brow["macro_ref"])
        ev_dir = macro_event["signal_direction"] if (macro_event and macro_event["failure"] is None) else "neutral"
        if lrow["macro_direction"] == ev_dir:
            macro_dir_match += 1

        nudge_ev = MACRO_NUDGE.get(macro_event["signal_direction"], 0.0) if macro_event else 0.0
        nudge_llm_macro = MACRO_NUDGE.get(lrow["macro_direction"], 0.0)

        dec_model = decision(u)
        dec_llm = lrow["decision"]
        dec_guard_macro_015 = decision(u + nudge_ev)
        dec_guard_llm_015 = dec_llm if abs(u) < 0.15 else dec_model
        dec_guard_llm_065 = dec_llm if abs(u) < 0.65 else dec_model
        dec_guard_llm_macro_015 = decision(u + nudge_llm_macro)

        records.append({
            "sample_id": alias,
            "batch": batch,
            "fit_window": brow["fit_window"],
            "main_cate": brow["main_cate"],
            "shop_id": shop_id,
            "tier": tier,
            "internal_margin": u,
            "has_macro": macro_event is not None and macro_event["failure"] is None,
            "model_pure": dec_model,
            "llm_unguarded": dec_llm,
            "guardrail_macro_015": dec_guard_macro_015,
            "guardrail_llm_015": dec_guard_llm_015,
            "guardrail_llm_065": dec_guard_llm_065,
            "guardrail_llm_macro_015": dec_guard_llm_macro_015,
        })

    strata = {
        "all_200": records,
        "strict_prior": [r for r in records if r["fit_window"] == "strictly_prior_batch"],
        "b01_same_batch": [r for r in records if r["fit_window"] == "held_out_same_batch_replay"],
    }
    assert (len(strata["all_200"]), len(strata["strict_prior"]), len(strata["b01_same_batch"])) == (200, 150, 50)

    arms = (
        "model_pure",
        "llm_unguarded",
        "guardrail_macro_015",
        "guardrail_llm_015",
        "guardrail_llm_065",
        "guardrail_llm_macro_015",
    )
    contrasts_spec = (
        ("llm_unguarded", "model_pure"),
        ("llm_unguarded", "guardrail_macro_015"),
        ("llm_unguarded", "guardrail_llm_015"),
        ("llm_unguarded", "guardrail_llm_065"),
        ("model_pure", "guardrail_macro_015"),
        ("model_pure", "guardrail_llm_015"),
        ("model_pure", "guardrail_llm_065"),
    )

    strata_summary = {}
    for sname, srecords in strata.items():
        arm_out = {}
        for arm in arms:
            m = _arm_metrics(srecords, arm)
            m["changes_vs_model_pure"] = _decision_changes(srecords, "model_pure", arm)
            m["changes_vs_llm_unguarded"] = _decision_changes(srecords, "llm_unguarded", arm)
            arm_out[arm] = m
        contrasts_out = {
            f"{a}_minus_{b}": _shop_bootstrap_contrast(srecords, a, b)
            for a, b in contrasts_spec
        }
        crit_015 = [r for r in srecords if abs(r["internal_margin"]) < 0.15]
        crit_065 = [r for r in srecords if abs(r["internal_margin"]) < 0.65]
        strata_summary[sname] = {
            "n": len(srecords),
            "unique_shops": len({r["shop_id"] for r in srecords}),
            "tier_distribution": {t: sum(r["tier"] == t for r in srecords) for t in TIERS},
            "with_valid_macro": sum(r["has_macro"] for r in srecords),
            "critical_zone_015_count": len(crit_015),
            "critical_zone_065_count": len(crit_065),
            "llm_model_agreement_rate": round(
                sum(r["model_pure"] == r["llm_unguarded"] for r in srecords) / len(srecords), 6
            ),
            "arms": arm_out,
            "paired_contrasts": contrasts_out,
        }

    # Verify exact numerical agreement with official copilot.evaluation.h2_result
    for sname in ("all_200", "strict_prior", "b01_same_batch"):
        off = official_h2_res["strata"][sname]
        ours_a = strata_summary[sname]["arms"]["model_pure"]["mean_cost"]
        ours_b = strata_summary[sname]["arms"]["guardrail_macro_015"]["mean_cost"]
        ours_diff = strata_summary[sname]["paired_contrasts"]["model_pure_minus_guardrail_macro_015"]
        assert math.isclose(off["cost_a_mean"], ours_a, abs_tol=1e-5)
        assert math.isclose(off["cost_b_mean"], ours_b, abs_tol=1e-5)
        assert math.isclose(off["paired_cost_reduction_mean"], ours_diff["mean_cost_reduction"], abs_tol=1e-5)
        assert all(math.isclose(off["paired_bootstrap_95"][i], ours_diff["item_bootstrap_95_mean"][i], abs_tol=1e-5) for i in (0, 1))

    # Per-batch breakdown (aggregate only, zero per-item truth)
    per_batch = {}
    for b in ("B01", "B02", "B03", "B04", "B05"):
        brecs = [r for r in records if r["batch"] == b]
        per_batch[b] = {
            "n": len(brecs),
            "fit_window": brecs[0]["fit_window"],
            "unique_shops": len({r["shop_id"] for r in brecs}),
            "critical_zone_015": sum(abs(r["internal_margin"]) < 0.15 for r in brecs),
            "critical_zone_065": sum(abs(r["internal_margin"]) < 0.65 for r in brecs),
            "arms": {
                arm: {
                    "total_cost": _arm_metrics(brecs, arm)["total_cost"],
                    "mean_cost": _arm_metrics(brecs, arm)["mean_cost"],
                    "release_rate": _arm_metrics(brecs, arm)["release_rate"],
                    "cd_false_allow": _arm_metrics(brecs, arm)["cd_false_allow"],
                    "sa_saved": _arm_metrics(brecs, arm)["sa_saved"],
                }
                for arm in ("model_pure", "llm_unguarded", "guardrail_macro_015", "guardrail_llm_015", "guardrail_llm_065")
            },
        }

    api_summary = json.loads((h2_dir / "llm_api_summary.json").read_bytes())

    output = {
        "schema": "h2-full-evaluation-v1",
        "mode": "h2_auto_blind",
        "evaluated_at": utcnow(),
        "model_version": release["model_version"],
        "freeze_record_sha256": sha256(freeze_raw).hexdigest(),
        "blind_sha256": sha256(blind_raw).hexdigest(),
        "seal_sha256": sha256(seal_raw).hexdigest(),
        "llm_blind_results_sha256": sha256(llm_raw).hexdigest(),
        "sealed_at": seal["sealed_at"],
        "official_h2_evaluate": {
            "primary": official_h2_res["primary"],
            "supports_h2": official_h2_res["supports_h2"],
            "strata": official_h2_res["strata"],
        },
        "llm_macro_direction_alignment_200": {
            "matched": macro_dir_match,
            "total": len(records),
            "rate": round(macro_dir_match / len(records), 6),
        },
        "api_telemetry": api_summary,
        "strata": strata_summary,
        "per_batch": per_batch,
    }

    encoded = json.dumps(output, ensure_ascii=False, indent=2) + "\n"
    if IDENTIFIER.search(encoded):
        raise ValueError("leakage_pattern_detected_in_evaluation_summary")

    out_path = h2_dir / "h2_evaluation_summary.json"
    out_path.write_text(encoded, encoding="utf-8")
    print(f"wrote {out_path} sha256={sha256(encoded.encode('utf-8')).hexdigest()}")
    print(f"official_h2_supports_h2={official_h2_res['supports_h2']}")
    for sname in ("all_200", "strict_prior", "b01_same_batch"):
        s = strata_summary[sname]
        print(f"=== {sname} (n={s['n']}, shops={s['unique_shops']}, crit015={s['critical_zone_015_count']}, crit065={s['critical_zone_065_count']}) ===")
        for arm in ("model_pure", "llm_unguarded", "guardrail_macro_015", "guardrail_llm_015", "guardrail_llm_065"):
            m = s["arms"][arm]
            print(
                f"  {arm:22s}: total={m['total_cost']:4d} mean={m['mean_cost']:.4f} "
                f"rel={m['release_rate']:.3f} cd_fa={m['cd_false_allow']:3d} "
                f"sa_saved={m['sa_saved']:2d}/{m['sa_total']:2d}({(m['sa_recall'] or 0):.3f})"
            )


if __name__ == "__main__":
    main()
