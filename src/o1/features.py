"""M1 product and shop features available at listing time."""

import numpy as np
import pandas as pd

CONTRACT = {
    "fulfillment_mode": "listing_day_partnership",
    "shop_main_cate": "listing_day_shop_profile",
    "shop_level": "listing_day_shop_profile",
    "supplier_layer": "listing_day_shop_profile",
    "has_price_ref": "listing_day_price_reference",
    "price": "listing_day_price_reference_log1p",
    "n_attr_rows": "listing_day_product_attributes",
    "n_attr_types": "listing_day_product_attributes",
    "is_complete": "listing_day_assets",
    "score_band": "listing_day_shop_profile_midpoint",
    "onsale_band": "listing_day_shop_profile_bucket",
    "follow_band": "listing_day_shop_profile_bucket",
    "is_old_shop": "listing_day_shop_profile",
    "is_fashion_shop": "listing_day_shop_profile",
    "is_mid_price_shop": "listing_day_shop_profile",
}
STATIC_COLUMNS = tuple(CONTRACT)
INPUT_COLUMNS = (*STATIC_COLUMNS, "shop_id", "supplier_id", "supplier_region", "cate_code", "attr_vals")
FEATURE_TIMING = {
    "F1": {"available": "listing_day; price references fit on eligible training rows",
           "features": (*STATIC_COLUMNS, "attr_rows_per_type", "follow_minus_onsale",
                        "price_ratio_to_cate_median", "price_z_in_main_cate", "price_pct_in_cate",
                        "region_frequency", "region_is_cn", "shop_category_agrees")},
    "F2": {"available": "latest shop snapshot at or before listing; registration equality only",
           "features": ("has_shop_hist", "log_cum_sku", "hit_rate_mid", "gmv_band",
                        "gmv_per_sku", "hit_rate_shrunk", "is_registered_this_batch")},
    "F3": {"available": "strictly earlier labeled batches; B01 outputs missing",
           "keys": ("main_mode", "cate", "region_mode", "supplier", "shop"),
           "features": ("p_sa", "p_cd", "gain", "utility", "count_share", "is_cold_shop_train")},
    "F4": {"available": "unlabeled listing batch; trend at or before listing",
           "features": ("batch_shop_share", "batch_supplier_share", "batch_cate_share",
                        "batch_shop_price_dev", "batch_cate_price_dev", "demand_latest",
                        "demand_mom", "demand_deviation", "supply_log", "supply_growth",
                        "blue_ocean", "main_tension_rank")},
    "F5": {"available": "same day managed text; models and vocabularies fit on strictly prior batches",
           "features": ("txt_chars", "txt_terms", "txt_mean_chars", "txt_p_S", "txt_p_A",
                        "txt_p_B", "txt_p_C", "txt_p_D", "txt_exp_gain")},
}
CATEGORICAL = ("fulfillment_mode", "shop_main_cate", "shop_level", "supplier_layer")


def numeric(column):
    return pd.to_numeric(column, errors="coerce").replace([np.inf, -np.inf], np.nan)


class StaticFeatures:
    def fit(self, frame):
        self.categories = {
            name: sorted(set(frame[name].str.strip()) - {""}) for name in CATEGORICAL
        }
        return self

    def transform(self, frame):
        result = pd.DataFrame(index=frame.index)
        for name in STATIC_COLUMNS:
            raw = frame[name].str.strip()
            if name in CATEGORICAL:
                result[name] = pd.Categorical(raw, categories=self.categories[name])
            elif name == "score_band":
                bounds = raw.str.extract(r"^([0-9.]+)-([0-9.]+)$")
                result[name] = (numeric(bounds[0]) + numeric(bounds[1])) / 2
            elif name in ("onsale_band", "follow_band"):
                result[name] = numeric(raw.str.extract(r"^b(0[0-9])$", expand=False))
            else:
                values = numeric(raw)
                if name == "price":
                    values = np.log1p(values.where(values > 0))
                elif name != "has_price_ref":
                    values = values.where(values >= 0)
                result[name] = values
        return result
