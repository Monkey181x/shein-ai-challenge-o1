"""Build and select measured five-group feature designs."""

import numpy as np
import pandas as pd

from .features import FEATURE_TIMING, StaticFeatures
from .price_features import build_static
from .snapshots import shop_features, trend_features
from .target_encoding import SHOP_ENCODINGS, target_features
from .text_oof import text_features

COLD_EXCLUSIONS = (*FEATURE_TIMING["F2"]["features"], *SHOP_ENCODINGS, "is_cold_shop_train")


class Design:
    def __init__(self, train, test, side, upto=5, routing=False):
        self.train = train.sort_index()
        self.test = test.sort_index()
        items = pd.concat((self.train, self.test)).sort_index()
        self.blocks = [StaticFeatures().fit(self.train).transform(items)]
        if upto >= 1:
            self.blocks.append(build_static(self.train, items, side.shops))
        if upto >= 2 or routing:
            self.history = shop_features(self.train, items, side)
            if upto >= 2:
                self.blocks.append(self.history)
        if upto >= 3:
            self.blocks.append(target_features(self.train, items))
        if upto >= 4:
            self.blocks.append(trend_features(items, side))
        if upto >= 5:
            self.blocks.append(text_features(self.train, items))

    def matrices(self, upto):
        x = self.blocks[upto] if upto <= 1 else pd.concat(self.blocks[1:upto + 1], axis=1)
        if not 0 < x.shape[1] < 115 or not x.columns.is_unique:
            raise ValueError("Dense feature matrix must have distinct columns and fewer than 115 features")
        return x.loc[self.train.index], x.loc[self.test.index]

    def routes(self):
        warm = self.test["shop_id"].isin(set(self.train["shop_id"])).to_numpy()
        hist = self.history.loc[self.test.index, "has_shop_hist"].to_numpy().astype(bool)
        return 2 * warm.astype(np.int8) + hist.astype(np.int8)
