"""Audit feature cutoffs and validate a private replay bundle without printing records."""

import argparse
import csv
from hashlib import sha256
import json
import math
from pathlib import Path
import sys

from eval_suite import ROOT, load_official, load_view

sys.path.insert(0, str(ROOT))
import predict

import numpy as np
import pandas as pd

from shop_bootstrap import ShopBootstrap
from src.o1.design import COLD_EXCLUSIONS, Design
from src.o1.io_utils import read_items
from src.o1.snapshots import SideTables
from src.o1.text_oof import SHAPE, OOS


def feature_checks(views):
    data = views / "Val-B03"
    train = read_items(data / "train.csv", labeled=True)
    test = read_items(data / "test.csv")
    side = SideTables(data)
    design = Design(train, test, side, routing=True)
    x, out = design.matrices(5)
    bi = design.train["batch_index"]
    target_columns = [name for name in x if name.startswith("te_") or name == "is_cold_shop_train"]
    text = [*SHAPE, *OOS]
    assert len(x.columns) == 77 and len(out.columns) == 77
    assert set(COLD_EXCLUSIONS) <= set(x.columns)
    assert not set(x.columns) & {"item_id", "shop_id", "supplier_id", "cate_code", "batch_index",
                                 "listing_batch", "is_similar", "is_kol_shop", "attr_vals"}
    assert x.loc[bi.eq(1), target_columns + text].isna().all().all()
    assert x.loc[bi.eq(2), target_columns].notna().all().all()
    assert x.loc[bi.eq(2), "te_cate_count_share"].gt(0).any()
    assert x.loc[design.train["fulfillment_mode"].ne("全托管"), text].isna().all().all()
    assert out.loc[design.test["fulfillment_mode"].eq("全托管"), "txt_p_S"].notna().any()
    print("77 dense columns; B01 F3/F5 missing, B02 prior-derived, masks and identifiers verified")


def bootstrap_check(view_root, official, m2):
    evaluator = load_official(official, "evaluate")
    name = "Val-Std"
    truth, items, group, cold, floor = load_view(evaluator, view_root, name)
    boot = ShopBootstrap(evaluator, truth, items, group, cold, floor)
    boot.weights[0] = 1
    boot.metrics[0] = boot.metric_groups(boot.weights[0])
    boot.cost_spans[0] = boot.weights[0] @ (boot.floor - boot.best)
    predictions = pd.read_csv(m2 / name / "m1.csv", index_col="item_id")
    value = boot.evaluate(predictions)
    official_values = json.loads((m2 / name / "result.json").read_text())["experiments"]["m1"]
    assert all(math.isclose(values[0], official_values[key], abs_tol=1e-12)
               for key, values in value.items())
    print("Bootstrap algebra agrees with the official evaluator at unit shop weights")


def perturbation_checks(views, fixtures):
    reference = views / "Val-Std"
    train = read_items(reference / "train.csv", labeled=True)
    test = read_items(reference / "test.csv")
    source = Design(train, test, SideTables(reference), routing=True).matrices(5)[1]
    for name in ("B05-shuffle", "B05-future"):
        base = fixtures / name
        altered = Design(train, read_items(base / "test.csv"), SideTables(base), routing=True)
        pd.testing.assert_frame_equal(source, altered.matrices(5)[1], check_exact=True)
        print(f"{name}: all 77 dense features exactly equal")
    base = fixtures / "B07-synthetic"
    train = read_items(base / "train.csv", labeled=True)
    tests = read_items(base / "test.csv")
    design = Design(train, tests, SideTables(base), routing=True)
    new = design.matrices(5)[1].loc["M2-SYNTHETIC-NEW"]
    assert new["has_shop_hist"] == new["te_shop_count_share"] == new["te_cate_count_share"] == 0.0
    assert new["is_registered_this_batch"] == 1.0 and math.isfinite(new["demand_latest"])
    print("B07: new shop and category exercise registration, absent history and demand fallback")


def replay_check(artifact, native, official):
    raw = artifact.read_bytes()
    packet = json.loads(raw)
    raw_attr = native.read_bytes()
    detail = json.loads(raw_attr)
    assert packet["schema_version"] == "v1"
    assert detail["bundle_sha256"] == sha256(raw).hexdigest()
    with (official / "human_review_sample.csv").open(encoding="utf-8-sig", newline="") as file:
        review = list(csv.DictReader(file))
    expected = sorted(sha256(row["item_id"].encode()).hexdigest()[:12] for row in review
                      if row["machine_verdict"] == "驳回" and row["human_verdict"] == "放行")
    assert [case["item_id_sha256_12"] for case in packet["cases"]] == expected and len(expected) == 40
    decoded = raw.decode("utf-8") + raw_attr.decode("utf-8")
    assert all(row["item_id"] not in decoded for row in review)
    assert all(f'"{key}"' not in decoded for key in ("tier", "human_verdict", "machine_verdict",
                                                    "human_note", "attr_vals", "item_id", "shop_id"))
    selection = set(expected)
    with (official / "train.csv").open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            if sha256(row["item_id"].encode()).hexdigest()[:12] in selection and row["attr_vals"]:
                assert row["attr_vals"] not in decoded
    cases = packet["cases"]
    assert sum(case["model"]["fit_window"] == "held_out_same_batch_replay" for case in cases) == 10
    for case, evidence in zip(cases, detail["cases"]):
        assert case["case_id"] == evidence["case_id"]
        model = case["model"]
        p = model["probabilities"]
        assert math.isclose(sum(p.values()), 1.0)
        assert math.isclose(model["decision_margin"], 12*p["S"] + 8*p["A"] - 3*p["C"] - 4*p["D"],
                            abs_tol=1e-12)
        attrs = evidence["attributions"]
        assert len(attrs) == 5
        assert [a["feature"] for a in attrs] == [a["feature"] for a in model["attributions"]]
        levels = [sum(abs(x) for x in obj["pred_contrib_logit_by_tier"].values()) for obj in attrs]
        assert np.all(np.diff(levels) <= 0)
    print(f"v1 blind coverage and matching LightGBM Top-5 sidecar verified, sha256={sha256(raw).hexdigest()}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path)
    parser.add_argument("--native", type=Path)
    parser.add_argument("--advanced-fixtures", type=Path)
    args = parser.parse_args()
    if args.replay or args.native:
        if not args.replay or not args.native:
            parser.error("--replay and --native are required together")
        replay_check(args.replay, args.native, ROOT / "data/raw/official")
    elif args.advanced_fixtures:
        perturbation_checks(ROOT / "data/experiments/m1", args.advanced_fixtures.resolve())
    else:
        feature_checks(ROOT / "data/experiments/m1")
        bootstrap_check(ROOT / "data/experiments/m1", ROOT / "data/raw/official", ROOT / "data/experiments/m2")


if __name__ == "__main__":
    main()
