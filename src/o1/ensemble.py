"""Single-thread deterministic shop-group bagging and LightGBM contributions."""

import numpy as np
from lightgbm import LGBMClassifier
from sklearn.model_selection import GroupKFold
from xgboost import XGBClassifier

from .config import SEED, TIERS
from .models import TIER_ENCODING

LGB = {
    "learning_rate": 0.03, "num_leaves": 31, "min_child_samples": 40, "subsample": 0.8,
    "subsample_freq": 1, "colsample_bytree": 0.75, "reg_alpha": 1, "reg_lambda": 5,
    "deterministic": True, "force_col_wise": True, "n_jobs": 1, "random_state": SEED,
    "feature_fraction_seed": SEED, "bagging_seed": SEED, "data_random_seed": SEED,
    "verbosity": -1,
}
XGB = {
    "tree_method": "hist", "learning_rate": 0.03, "max_depth": 5, "min_child_weight": 20,
    "subsample": 0.8, "colsample_bytree": 0.75, "reg_alpha": 1, "reg_lambda": 5,
    "n_jobs": 1, "nthread": 1, "random_state": SEED, "enable_categorical": True,
}
ROUNDS = 145


class GroupEnsemble:
    def __init__(self, kind, rounds=ROUNDS, max_bin=None):
        self.kind = kind
        self.rounds = rounds
        self.max_bin = max_bin

    def fit(self, x, train, weights=None):
        targets = train["tier"].map(TIER_ENCODING).to_numpy()
        groups = train["shop_id"]
        total_groups = groups.nunique()
        n = min(5, total_groups)
        indices = [fit for fit, _ in GroupKFold(n_splits=n).split(x, targets, groups)] if n > 1 else [
            np.arange(len(x))
        ]
        self.members = []
        for fit in indices:
            classes, labels = np.unique(targets[fit], return_inverse=True)
            model = None
            if len(classes) > 1:
                multi = len(classes) > 2
                options = {} if self.max_bin is None else {"max_bin": self.max_bin}
                if self.kind == "lgb":
                    model = LGBMClassifier(objective="multiclass" if multi else "binary",
                                           n_estimators=self.rounds, **LGB, **options)
                else:
                    model = XGBClassifier(objective="multi:softprob" if multi else "binary:logistic",
                                          n_estimators=self.rounds, **XGB, **options)
                model.fit(x.iloc[fit], labels, sample_weight=None if weights is None else weights[fit])
            self.members.append((classes, model))
        return self

    def probabilities(self, x):
        p = np.zeros((len(x), len(TIERS)))
        for classes, model in self.members:
            if model is None:
                p[:, classes[0]] += 1
            else:
                p[:, classes] += model.predict_proba(x)
        return p / len(self.members)

    def contributions(self, x):
        if self.kind != "lgb" or any(len(classes) != len(TIERS) for classes, _ in self.members):
            raise ValueError("Native five-class contributions require five fitted LightGBM classes")
        p = np.stack([model.booster_.predict(x, pred_contrib=True, num_threads=1)
                      .reshape(len(x), len(TIERS), x.shape[1] + 1) for _, model in self.members])
        return p.mean(axis=0)
