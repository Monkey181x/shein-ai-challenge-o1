#!/usr/bin/env python3
"""Export a blind replay of the 40 official review disagreements."""

import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True

from copilot.priority import build_priority_queue
from src.o1.config import FINAL_CANDIDATE, MODEL_VERSION, TIERS, enforce_single_thread

enforce_single_thread()

import numpy as np

from eval_suite import write_json
from src.o1.experiment import Experiment, named_candidate
from src.o1.features import STATIC_COLUMNS
from src.o1.io_utils import read_items
from src.o1.models import decision_margin
from src.o1.pipeline import fit_static
from src.o1.snapshots import SideTables

CATEGORY_GROUPS = {
    "服饰鞋包": ("Women Apparel", "Men", "Kids", "Shoes", "Underwear & Sleepwear",
                 "Apparel Accessories", "Bags & Luggage", "Jewelry & Watches"),
    "家居日用": ("Home & Living", "Home Textile", "Tools & Home Improvement",
                 "Office & School Supplies", "Pet Supplies"),
    "数码车品": ("Automotive", "Cell Phones & Accessories", "Electronics"),
    "美妆母婴": ("Beauty & Health", "Baby"),
    "运动玩具": ("Sports & Outdoor", "Toys & Games"),
}
CATEGORY_MAP = {name: bucket for bucket, names in CATEGORY_GROUPS.items() for name in names}
FEATURE_LABELS = {
    "fulfillment_mode": "合作模式", "shop_main_cate": "店铺主营品类",
    "shop_level": "商家层级", "supplier_layer": "供应商层级",
    "has_price_ref": "站内比价可用", "price": "参考价格",
    "n_attr_rows": "已填属性数量", "n_attr_types": "已填属性种类",
    "is_complete": "商品素材完备", "score_band": "店铺评分带",
    "onsale_band": "在售规模带", "follow_band": "关注规模带",
    "is_old_shop": "老店标记", "is_fashion_shop": "时尚店标记",
    "is_mid_price_shop": "中价店标记",
}
M2_LABELS = {
    "attr_rows_per_type": "每类属性条数", "follow_minus_onsale": "关注与在售规模差",
    "price_ratio_to_cate_median": "同类相对价格", "price_z_in_main_cate": "主营价格偏离",
    "price_pct_in_cate": "同类价格分位", "region_frequency": "供应区域频率",
    "region_is_cn": "供应区域归属", "shop_category_agrees": "主营类目一致性",
    "has_shop_hist": "店铺有历史", "log_cum_sku": "店铺历史规模", "hit_rate_mid": "店铺历史命中率",
    "gmv_band": "店铺历史销售带", "gmv_per_sku": "历史单品销售带", "hit_rate_shrunk": "平滑历史命中率",
    "is_registered_this_batch": "当期注册", "is_cold_shop_train": "此前训练店铺",
    "batch_shop_share": "当批店铺商品占比", "batch_supplier_share": "当批供应商商品占比",
    "batch_cate_share": "当批类目商品占比", "batch_shop_price_dev": "当批同店价格偏离",
    "batch_cate_price_dev": "当批同类价格偏离", "demand_latest": "最近类目需求", "demand_mom": "类目需求动能",
    "demand_deviation": "类目需求偏离", "supply_log": "当批类目供给", "supply_growth": "类目供给增速",
    "blue_ocean": "类目供需张力", "main_tension_rank": "主营供需分位", "txt_chars": "属性字符数",
    "txt_terms": "属性词项数", "txt_mean_chars": "平均属性词长", "txt_exp_gain": "属性文本期望增益",
}
ENTITY = {"main_mode": "主营与合作模式", "cate": "叶子类目", "region_mode": "区域与合作模式",
          "supplier": "供应商", "shop": "店铺"}
ESTIMATE = {"p_sa": "前序热卖概率", "p_cd": "前序低销概率", "gain": "前序期望增益",
            "utility": "前序决策边际", "count_share": "前序样本占比"}


def feature_label(name):
    if name.startswith("te_"):
        for entity, title in ENTITY.items():
            prefix = f"te_{entity}_"
            if name.startswith(prefix):
                return title + ESTIMATE[name.removeprefix(prefix)]
    if name.startswith("txt_p_"):
        return "属性文本预测" + name[-1] + "档概率"
    return FEATURE_LABELS[name] if name in FEATURE_LABELS else M2_LABELS[name]


def digest(item):
    return sha256(item.encode("utf-8")).hexdigest()[:12]


def price_band(value):
    if not value or not np.isfinite(float(value)) or float(value) <= 0:
        return "无参考价"
    price = float(value)
    for boundary, band in ((10, "低于10"), (25, "10至25"), (60, "25至60")):
        if price < boundary:
            return band
    return "60及以上"


def profile(row, shop, prior_shops):
    attr_count = int(row["n_attr_rows"] or "-1")
    mode = row["fulfillment_mode"]
    return {
        "category_group": CATEGORY_MAP.get(row["shop_main_cate"], "其他或未知"),
        "fulfillment_mode": mode if mode in {"全托管", "半托管", "自运营"} else "未知",
        "price_band": price_band(row["price"]),
        "attribute_coverage": "缺失" if attr_count < 0 else (
            "0至5项" if attr_count < 6 else "6至12项" if attr_count < 13 else "13项及以上"
        ),
        "assets_complete": row["is_complete"] == "1",
        "shop_prior_status": "此前有训练记录" if shop and shop in prior_shops else "此前无训练记录",
    }


def review_ids(official):
    with (official / "human_review_sample.csv").open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        ids = [row["item_id"].strip() for row in reader
               if row["machine_verdict"].strip() == "驳回" and row["human_verdict"].strip() == "放行"]
    if len(ids) != 40 or len(set(ids)) != 40 or "" in ids or len({digest(item) for item in ids}) != 40:
        raise ValueError("Official disagreement coverage or case digest uniqueness is not 40/40")
    return sorted(ids, key=digest)


def load_macro_snapshots(path):
    if path is None:
        return {}
    fields = (
        "source_url", "robots_url", "robots_ok", "robots_sha256",
        "robots_http_status", "source_http_status", "event_time", "fetched_at",
        "excerpt", "content_sha256", "excerpt_sha256", "signal_direction",
        "scope", "query", "failure",
    )
    snapshots = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        event = row.get("event", row)
        cate = event["query"]["main_cate"]
        snapshots[cate] = {field: event[field] for field in fields}
    return snapshots


def export(official, destination, native_path=None, schema="v0", macro_evidence=None, sync_public=False):
    ids = review_ids(official)
    train = read_items(official / "train.csv", labeled=True)
    items = train.loc[ids].drop(columns="tier")
    fit_pool = train.drop(index=ids)
    with (official / "train.csv").open(encoding="utf-8-sig", newline="") as file:
        shops = {row["item_id"].strip(): row["shop_id"].strip() for row in csv.DictReader(file)}
    model_results = {}
    native_cases = {}
    candidate = named_candidate(FINAL_CANDIDATE)
    side = SideTables(official) if schema == "v1" else None
    for batch, rows in items.sort_index().groupby("batch_index", sort=True):
        prior = fit_pool.loc[fit_pool["batch_index"] < batch]
        first_batch = prior.empty
        # No prior settlement exists for B01. Use disjoint same-batch examples
        # only for this retrospective v0 replay and identify them in the artifact.
        fit_rows = fit_pool.loc[fit_pool["batch_index"] == batch] if first_batch else prior
        if schema == "v1":
            cohort = train.loc[train["batch_index"].eq(batch) & ~train.index.isin(fit_rows.index)].drop(columns="tier")
            experiment = Experiment(fit_rows, cohort, side, [candidate])
            fitted = experiment.predict(candidate, explain=rows.index)
            positions = experiment.target.design.test.index.get_indexer(rows.index)
            probabilities, margins = fitted["probabilities"][positions], fitted["margin"][positions]
            native = fitted["contributions"][:, :, :-1]
            names = fitted["attribution_names"]
            priorities = np.abs(native).sum(axis=1)
            tops = [[names[i] for i in sorted(range(len(names)), key=lambda i: (-row[i], names[i]))[:5]]
                    for row in priorities]
            effects = experiment.explain_margin(
                candidate, fitted, {name for top in tops for name in top}, rows.index
            )
            kind = ("calibrated_model_probability" if candidate.temperature and fitted["diagnostics"]["folds"]
                    else "uncalibrated_model_probability")
        else:
            encoder, model = fit_static(fit_rows)
            features = encoder.transform(rows)
            probabilities = model.probabilities(features)
            margins = decision_margin(probabilities)
            effects = {}
            for name in STATIC_COLUMNS:
                hidden = features.copy()
                hidden[name] = hidden[name].where(np.zeros(len(hidden), dtype=bool))
                effects[name] = margins - decision_margin(model.probabilities(hidden))
            tops = [sorted(STATIC_COLUMNS, key=lambda name: (-abs(effects[name][i]), name))[:5]
                    for i in range(len(rows))]
            kind = "uncalibrated_v0_model_probability"
        prior_shops = {shops[item] for item in prior.index}
        for position, (item, row) in enumerate(rows.iterrows()):
            top = tops[position]
            if schema == "v1":
                native_cases[item] = [
                    {"feature": feature_label(name),
                     "pred_contrib_logit_by_tier": dict(zip(TIERS, native[position, :, names.index(name)].tolist()))}
                    for name in top
                ]
            model_results[item] = {
                "profile": profile(row, shops[item], prior_shops),
                "model": {
                    "version": MODEL_VERSION if schema == "v1" else "m1-static-lgbm-v0",
                    "probability_kind": kind,
                    "fit_window": "held_out_same_batch_replay" if first_batch else "strictly_prior_batch",
                    "probabilities": dict(zip(TIERS, probabilities[position].tolist())),
                    "decision_margin": float(margins[position]),
                    "attribution_method": "observed_margin_minus_margin_with_one_feature_missing",
                    "attributions": [
                        {"feature": feature_label(name), "margin_delta": float(effects[name][position])}
                        for name in top if schema == "v1" or abs(effects[name][position]) > 1e-12
                    ],
                },
            }
    cases = [
        {"case_id": f"CASE-{index:03d}", "item_id_sha256_12": digest(item), **model_results[item]}
        for index, item in enumerate(ids, start=1)
    ]
    result = {"schema_version": schema, "case_count": len(cases), "cases": cases}
    if schema == "v1":
        whitelist_path = ROOT / "data/copilot/m2_feature_labels_v1.json"
        whitelist = set(json.loads(whitelist_path.read_bytes())["labels"])
        used_labels = {attr["feature"] for case in cases for attr in case["model"]["attributions"]}
        if not used_labels <= whitelist:
            raise ValueError(f"attribution labels outside whitelist: {sorted(used_labels - whitelist)}")
        macro_snapshots = load_macro_snapshots(macro_evidence)
        priority_by_id, priority_summary = build_priority_queue(cases, macro_snapshots)
        for index, (item, case) in enumerate(zip(ids, cases), start=1):
            case["native_attributions"] = native_cases[item]
            cate = case["profile"]["category_group"]
            if cate in macro_snapshots:
                case["macro_snapshot"] = macro_snapshots[cate]
            case["priority"] = priority_by_id[case["case_id"]]
        if macro_snapshots:
            result["macro_snapshots"] = macro_snapshots
        result["priority_queue"] = priority_summary
    if destination.exists():
        raise FileExistsError(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    write_json(destination, result)
    bundle_sha = sha256(destination.read_bytes()).hexdigest()
    if native_path:
        write_json(native_path, {"schema_version": "v1-native-pred-contrib",
                                 "bundle_sha256": bundle_sha,
                                 "method": "mean_fold_lgb_native_logit_contribution_ranked_by_l1",
                                 "cases": [{"case_id": f"CASE-{i:03d}", "attributions": native_cases[item]}
                                           for i, item in enumerate(ids, start=1)]})
        print(f"native_path={native_path} sha256={sha256(native_path.read_bytes()).hexdigest()}")
    if sync_public and schema == "v1":
        public_dir = ROOT / "copilot/data"
        public_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(destination, public_dir / "replay_bundle.json")
        if native_path:
            shutil.copyfile(native_path, public_dir / "replay_bundle_native.json")
        print(f"public_bundle={public_dir / 'replay_bundle.json'} sha256={bundle_sha}")
    print(f"cases={len(cases)} same_batch_replay="
          f"{sum(case['model']['fit_window'] == 'held_out_same_batch_replay' for case in cases)}")
    print(f"path={destination} sha256={bundle_sha}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--official", type=Path, default=ROOT / "data/raw/official")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--schema", choices=("v0", "v1"), default="v0")
    parser.add_argument("--native-out", type=Path)
    parser.add_argument("--macro-evidence", type=Path, help="verified evidence.jsonl for v1 macro snapshots")
    parser.add_argument("--sync-public", action="store_true", help="sync v1 bundle to copilot/data/replay_bundle.json")
    args = parser.parse_args()
    out = (args.out or ROOT / f"data/copilot/replay_bundle_{args.schema}.json").resolve()
    native = args.native_out
    if args.schema == "v1" and native is None:
        native = out.with_name(out.stem + "_native.json")
    if native and (args.schema != "v1" or native.exists() or native.resolve() == out):
        parser.error("native output must be a fresh, distinct path for v1")
    export(
        args.official.resolve(),
        out,
        native.resolve() if native else None,
        args.schema,
        args.macro_evidence.resolve() if args.macro_evidence else None,
        args.sync_public,
    )


if __name__ == "__main__":
    main()
