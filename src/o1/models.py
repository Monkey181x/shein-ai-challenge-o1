"""Five-tier M1 fallback with the official ranking gain and decision cost."""

import numpy as np
from lightgbm import LGBMClassifier

from .config import COST_ALLOW, COST_REJECT, GAIN, SEED, TIERS

TIER_ENCODING = {tier: index for index, tier in enumerate(TIERS)}


class StaticClassifier:
    def fit(self, features, tiers):
        labels = tiers.map(TIER_ENCODING).to_numpy()
        self.classes = np.unique(labels)
        self.estimator = None
        if len(self.classes) > 1:
            self.estimator = LGBMClassifier(
                objective="multiclass" if len(self.classes) > 2 else "binary",
                n_estimators=110, learning_rate=0.04, num_leaves=23,
                min_child_samples=45, reg_lambda=1.0, verbosity=-1,
                deterministic=True, force_col_wise=True, n_jobs=1, random_state=SEED,
                feature_fraction_seed=SEED, bagging_seed=SEED, data_random_seed=SEED,
            )
            self.estimator.fit(features, labels)
        return self

    def probabilities(self, features):
        p = np.zeros((len(features), len(TIERS)))
        if self.estimator is None:
            p[:, self.classes[0]] = 1.0
        else:
            p[:, self.estimator.classes_] = self.estimator.predict_proba(features, num_threads=1)
        if not np.isfinite(p).all() or not np.allclose(p.sum(axis=1), 1.0):
            raise ValueError("Invalid tier probabilities")
        return p

    def contributions(self, features):
        if self.estimator is None or len(self.classes) != len(TIERS):
            raise ValueError("Native five-class contributions require five fitted classes")
        return self.estimator.booster_.predict(features, pred_contrib=True, num_threads=1).reshape(
            len(features), len(TIERS), features.shape[1] + 1
        )


def ranking_score(probabilities):
    return np.clip(probabilities @ np.asarray(GAIN) / max(GAIN), 0.0, 1.0)


def decision_margin(probabilities):
    return probabilities @ (np.asarray(COST_REJECT) - np.asarray(COST_ALLOW))
