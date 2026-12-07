"""Cross-check cold membership, historical alignment, and paired shop draws."""

import argparse
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
from unittest.mock import patch

from eval_suite import ROOT, VAL_VIEWS, load_official, load_view, write_json

sys.path.insert(0, str(ROOT))
import predict

import numpy as np
import pandas as pd

from shop_bootstrap import ShopBootstrap
from src.o1.ensemble import GroupEnsemble
from src.o1.experiment import Fold
from src.o1.features import FEATURE_TIMING
from src.o1.io_utils import read_items
from src.o1.ranking import align
from src.o1.snapshots import SideTables, latest
from src.o1.target_encoding import NAMES


def official_draw(evaluator, truth, groups, cold, floor, prediction, ids, weights):
    tt, gg, cc, ff, ss, dd = ({} for _ in range(6))
    for position, (item, count) in enumerate(zip(ids, weights)):
        for i in range(int(count)):
            key = f"{position:07d}/{i:04d}"
            tt[key], gg[key], cc[key], ff[key] = truth[item], groups[item], cold[item], floor[item]
            ss[key], dd[key] = prediction.loc[item, ["score", "decision"]]
    with redirect_stdout(StringIO()):
        total = evaluator.report(tt, ss, dd, gg, is_cold=cc, floor_dec=ff)
    return [total, evaluator.eval_cold(tt, ss, cc)[3], evaluator.eval_decision(tt, dd, ss, ff)[1]]


def verify_alignment():
    items = pd.DataFrame({"shop_main_cate": ["regular"] * 5 + ["small"] * 3 + [""]})
    raw = np.array((2, 4, 5, -2, 0, -.1, -.3, 2, 1))
    expected = np.array((.1, .3, .8, .6, .1, .8, .4, .15, .23))
    aligned = align(raw, expected, items, True)
    mask = np.arange(len(items)) < 5
    group = expected[mask].mean() + expected[mask].std() * (
        raw[mask] - raw[mask].mean()
    ) / (raw[mask].std() + 1e-6)
    global_fallback = expected.mean() + expected.std() * (raw - raw.mean()) / (raw.std() + 1e-6)
    assert np.array_equal(aligned[mask], group) and np.array_equal(aligned[~mask], global_fallback[~mask])


def verify_expert(source):
    train = read_items(source / "train.csv", labeled=True)
    test = read_items(source / "test.csv")
    fold = Fold(train, test, SideTables(source), 5, routing=True)
    permitted = {name for group in ("F1", "F4", "F5") for name in FEATURE_TIMING[group]["features"]}
    permitted.update(name for name in NAMES if name.startswith(("te_main_mode_", "te_cate_", "te_region_mode_")))

    def inspect_fit(model, x, labels, weights):
        assert set(x) == permitted and len(x.columns) == 59
        assert model.kind == "lgb" and model.rounds == 60 and model.max_bin == 63
        assert weights is None and len(labels) == len(train)
        return model

    def inspect_predict(model, x):
        assert set(x) == permitted and len(x) == len(test)
        return np.tile(np.asarray([0.2] * 5), (len(x), 1))

    with patch.object(GroupEnsemble, "fit", inspect_fit), patch.object(GroupEnsemble, "probabilities", inspect_predict):
        assert fold.head("light", 5).shape == (len(test), 5)
    return len(permitted)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "data/experiments/m2/cold-followup/audit.json")
    args = parser.parse_args()
    views = ROOT / "data/experiments/m1"
    evaluator = load_official(ROOT / "data/raw/official", "evaluate")
    verify_alignment()
    output = {"archived_alignment_rule": "category moments, global fallback for n<5", "views": {}}
    prior_draws = {}
    for view in VAL_VIEWS:
        truth, items, groups, cold, floor = load_view(evaluator, views, view)
        boot = ShopBootstrap(evaluator, truth, items, groups, cold, floor)
        prior_draws[view] = boot.weights
        f3 = pd.read_csv(ROOT / "data/experiments/m2" / view / "f3.csv", index_col="item_id")
        result = boot.evaluate(f3)
        order = ("total", "cold_ndcg_adj", "decision_increment")
        tracked = (0, 19, 99, 199)
        for i in tracked:
            explicit = official_draw(evaluator, truth, groups, cold, floor, f3, boot.ids, boot.weights[i])
            assert np.allclose(explicit, [result[name][i] for name in order], rtol=0, atol=1e-12)
        source = views / view
        train = read_items(source / "train.csv", labeled=True)
        test = read_items(source / "test.csv")
        seen = test["shop_id"].isin(set(train["shop_id"]))
        history = SideTables(source).shop_history
        snapshot = latest(history, int(test["batch_index"].max()), "shop_id")
        has_history = pd.to_numeric(test["shop_id"].map(snapshot["cum_sku"]), errors="coerce").fillna(0) > 0
        routes = 2 * seen.to_numpy().astype(int) + has_history.to_numpy().astype(int)
        official = np.array([cold[item] for item in test.index])
        assert np.array_equal(official, (~seen & test["shop_id"].ne("")).to_numpy())
        output["views"][view] = {
            "official_cold_items": int(official.sum()),
            "official_cold_shops": int(test.loc[official, "shop_id"].nunique()),
            "official_cold_main_categories": int(test.loc[official, "shop_main_cate"].nunique()),
            "routes": np.bincount(routes, minlength=4).tolist(),
            "replicates_checked_against_official": list(tracked),
        }
        print(view, output["views"][view])
    assert np.array_equal(prior_draws["Val-Std"], prior_draws["Val-Lag2"])
    output["paired_std_lag2"] = True
    output["expert_input_columns"] = verify_expert(views / "Val-B03")
    print(f"Expert mask verified: {output['expert_input_columns']} permitted features")
    write_json(args.out, output)


if __name__ == "__main__":
    main()
