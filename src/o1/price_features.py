"""Listing-day static enrichments and training-only price reference distributions."""

import numpy as np
import pandas as pd

from .features import StaticFeatures, numeric

PRICE_LEVELS = (("cate_code",), ("shop_main_cate", "fulfillment_mode"), ("shop_main_cate",))


def grouped_prices(frame):
    source = frame.copy()
    price = numeric(source["price"])
    source["amount"] = price.where(price > 0)
    source = source.dropna(subset=["amount"])
    levels = []
    for fields in PRICE_LEVELS:
        grouper = fields[0] if len(fields) == 1 else list(fields)
        groups = source.groupby(grouper, sort=True)["amount"]
        levels.append({key: np.sort(values.to_numpy()) for key, values in groups})
    return levels, np.sort(source["amount"].to_numpy())


def price_reference(target, levels, overall):
    estimates = np.full((len(target), 3), np.nan)
    if overall.size == 0:
        return estimates
    fields = ["cate_code", "shop_main_cate", "fulfillment_mode", "price"]
    price_series = numeric(target["price"])
    for i, ((cate, main, mode, _), price) in enumerate(zip(
            target[fields].itertuples(index=False, name=None), price_series)):
        if not np.isfinite(price) or price <= 0:
            continue
        parent = levels[2].get(main, overall)
        median = float(np.median(parent))
        pct = np.searchsorted(parent, price, side="right") / len(parent)
        for values in (levels[1].get((main, mode)), levels[0].get(cate)):
            if values is not None:
                weight = len(values) / (len(values) + 12)
                median = (1 - weight) * median + weight * np.median(values)
                pct = (1 - weight) * pct + weight * np.searchsorted(values, price, side="right") / len(values)
        logged = np.log1p(parent)
        estimates[i] = (price / median, (np.log1p(price) - logged.mean()) / (logged.std() + 0.1), pct)
    return estimates


def build_static(train, items, shops):
    basic = StaticFeatures().fit(train).transform(items)
    basic["attr_rows_per_type"] = basic["n_attr_rows"] / basic["n_attr_types"].where(basic["n_attr_types"] > 0)
    basic["follow_minus_onsale"] = basic["follow_band"] - basic["onsale_band"]
    current_main = items["shop_id"].map(shops["main_category"])
    first = numeric(items["shop_id"].map(shops["register_batch"]).str.extract(r"^B([0-9]+)$", expand=False))
    basic["shop_category_agrees"] = current_main.eq(items["shop_main_cate"]).where(
        current_main.notna() & current_main.ne("") & items["shop_main_cate"].ne("")
        & first.le(items["batch_index"])
    ).astype(float)
    basic["region_is_cn"] = items["supplier_region"].eq("CN").where(
        items["supplier_region"].ne("")
    ).astype(float)
    refs = []
    for batch, rows in items.groupby("batch_index", sort=True):
        prior = train.loc[train["batch_index"] < batch]
        if prior.empty:
            # Same-batch prices are static and unlabeled; use only B01 training items.
            prior = train.loc[train["batch_index"] == batch]
        levels, overall = grouped_prices(prior)
        cols = ["price_ratio_to_cate_median", "price_z_in_main_cate", "price_pct_in_cate"]
        transformed = pd.DataFrame(price_reference(rows, levels, overall), index=rows.index, columns=cols)
        frequencies = prior["supplier_region"].value_counts(normalize=True, sort=False)
        transformed["region_frequency"] = rows["supplier_region"].map(frequencies).fillna(0)
        refs.append(transformed)
    return basic.join(pd.concat(refs))
