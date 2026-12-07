"""Shop and category snapshots with explicit per-listing cutoffs."""

import numpy as np
import pandas as pd

from .features import numeric
from .io_utils import read_side


class SideTables:
    def __init__(self, source):
        self.shops = read_side(source / "shop.csv",
                               ("shop_id", "register_batch", "main_category"), optional=True)
        self.shops = self.shops.set_index("shop_id", verify_integrity=True)
        self.shop_history = read_side(source / "shop_hist_monthly.csv",
                                      ("shop_id", "batch", "cum_sku", "hit_rate_band", "gmv_band"),
                                      optional=True)
        self.trends = read_side(source / "category_trend.csv",
                               ("cate_code", "batch", "demand_index", "supply_count"), optional=True)


def latest(table, batch, key):
    if table.empty:
        return table.set_index(key)
    available = table.loc[table["batch_index"] <= batch].sort_values([key, "batch_index"])
    return available.drop_duplicates(key, keep="last").set_index(key)


def shop_features(train, items, side):
    history = side.shop_history
    parts = []
    for batch, rows in items.groupby("batch_index", sort=True):
        snapshot = latest(history, batch, "shop_id")
        cum = numeric(rows["shop_id"].map(snapshot["cum_sku"])).fillna(0).clip(lower=0)
        gmv = numeric(rows["shop_id"].map(snapshot["gmv_band"]))
        gmv = gmv.where(gmv > 0)
        rates = rows["shop_id"].map(snapshot["hit_rate_band"]).str.extract(
            r"^\s*([0-9.]+)%?\s*[-–~]\s*([0-9.]+)%?\s*$"
        )
        hit = (numeric(rates[0]) + numeric(rates[1])) / 200
        registrations = rows["shop_id"].map(side.shops["register_batch"]).str.extract(
            r"^B([0-9]+)$", expand=False
        )
        registered = numeric(registrations)
        parts.append(pd.DataFrame({
            "has_shop_hist": cum.gt(0).astype(float), "log_cum_sku": np.log1p(cum),
            "hit_rate_mid": hit, "gmv_band": gmv, "gmv_per_sku": gmv / cum.where(cum > 0),
            "is_registered_this_batch": registered.eq(batch).astype(float),
        }, index=rows.index))
    result = pd.concat(parts)
    prior_group = ["fulfillment_mode", "shop_main_cate"]
    combined = items[prior_group + ["batch_index"]].join(result[["hit_rate_mid"]])
    for batch, rows in combined.groupby("batch_index", sort=True):
        past = combined.loc[combined.index.isin(train.index) & (combined["batch_index"] < batch)]
        prior = past.groupby(prior_group, sort=True)["hit_rate_mid"].mean()
        lookup = pd.MultiIndex.from_frame(rows[prior_group])
        mu = pd.Series(prior.reindex(lookup).to_numpy(), index=rows.index)
        mu = mu.fillna(past["hit_rate_mid"].mean())
        n = np.expm1(result.loc[rows.index, "log_cum_sku"])
        raw = rows["hit_rate_mid"]
        result.loc[rows.index, "hit_rate_shrunk"] = (n * raw.fillna(mu) + 8 * mu) / (n + 8)
    return result


def category_features(rows, table, batch):
    result = pd.DataFrame(index=rows.index)
    keys = ("shop_id", "supplier_id", "cate_code")
    aliases = ("shop", "supplier", "cate")
    logprice = np.log1p(numeric(rows["price"]).where(lambda x: x > 0))
    for name, alias in zip(keys, aliases):
        result[f"batch_{alias}_share"] = rows.groupby(name, sort=True)[name].transform("size") / len(rows)
        if alias != "supplier":
            mean = logprice.groupby(rows[name], sort=True).transform("mean")
            result[f"batch_{alias}_price_dev"] = logprice - mean
    allowed = table.loc[table["batch_index"] <= batch].copy() if not table.empty else table.copy()
    for feature in ("demand_index", "supply_count"):
        allowed[feature] = numeric(allowed[feature])
    demand_table = allowed.dropna(subset=["demand_index"])
    last = latest(demand_table, batch, "cate_code")
    previous = latest(demand_table, batch - 1, "cate_code")
    historic = demand_table.groupby("cate_code", sort=True)["demand_index"].mean()
    dem = rows["cate_code"].map(last["demand_index"])
    fallback = dem.groupby(rows["shop_main_cate"], sort=True).transform("mean")
    result["demand_latest"] = dem.fillna(fallback).fillna(dem.mean())
    result["demand_mom"] = dem / rows["cate_code"].map(previous["demand_index"]).replace(0, np.nan) - 1
    result["demand_deviation"] = dem - rows["cate_code"].map(historic)
    supply_table = allowed.dropna(subset=["supply_count"])
    current = latest(supply_table, batch, "cate_code")
    before = latest(supply_table, batch - 1, "cate_code")
    supply = rows["cate_code"].map(current["supply_count"])
    if "batch_index" in current:
        supply = supply.where(rows["cate_code"].map(current["batch_index"]).eq(batch))
    # No trend row for a new category: observed unlabeled batch size is the supply proxy.
    current_supply = supply.fillna(result["batch_cate_share"] * len(rows)).clip(lower=0)
    result["supply_log"] = np.log1p(current_supply)
    result["supply_growth"] = result["supply_log"] - np.log1p(rows["cate_code"].map(before["supply_count"]))
    result["blue_ocean"] = np.log1p(result["demand_latest"].clip(lower=0)) - 0.5 * result["supply_log"]
    result["main_tension_rank"] = result["blue_ocean"].groupby(
        rows["shop_main_cate"], sort=True
    ).rank(method="average", pct=True)
    return result


def trend_features(items, side):
    return pd.concat([category_features(rows, side.trends, batch)
                      for batch, rows in items.groupby("batch_index", sort=True)])
