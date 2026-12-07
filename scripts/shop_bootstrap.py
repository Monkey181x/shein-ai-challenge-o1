"""Paired cluster bootstrap with official metric algebra and stable item ties."""

import numpy as np
import pandas as pd

REPLICATES = 200
DISCOUNT = 1 / np.log2(np.arange(2, 102))


def interval(values):
    return [float(value) for value in np.quantile(values, [0.025, 0.5, 0.975])]


class ShopBootstrap:
    def __init__(self, evaluator, truth, items, groups, cold, floor):
        self.ids = sorted(truth)
        shops = {row["item_id"]: row["shop_id"] for row in items}
        cluster, uniques = pd.factorize(pd.Index([shops[key] or key for key in self.ids]), sort=True)
        generator = np.random.default_rng(42)
        counts = generator.multinomial(len(uniques), np.full(len(uniques), 1 / len(uniques)),
                                       size=REPLICATES)
        self.weights = counts[:, cluster]
        self.groups = np.array([groups[key] for key in self.ids])
        self.keys = sorted(set(self.groups))
        self.cold = np.array([cold[key] for key in self.ids])
        self.gains = np.array([evaluator.GAIN[truth[key]] for key in self.ids])
        self.allow = np.array([evaluator.COST[(truth[key], "放行")] for key in self.ids])
        reject = np.array([evaluator.COST[(truth[key], "驳回")] for key in self.ids])
        self.reject = reject
        self.best = np.minimum(self.allow, reject)
        self.floor = np.where([floor[key] == "放行" for key in self.ids], self.allow, reject)
        self.metrics = [self.metric_groups(weight) for weight in self.weights]
        self.cost_spans = self.weights @ (self.floor - self.best)

    def metric_groups(self, weights):
        enough = []
        merge = np.zeros(len(weights), dtype=bool)
        for group in self.keys:
            member = self.groups == group
            n = weights[member].sum()
            if n >= 20:
                enough.append(member)
            elif n:
                merge |= member
        if merge.any():
            enough.append(merge)
        return enough

    def normalized(self, order, member, weights):
        actual_index = order[member[order]]
        repeated = np.repeat(self.gains[actual_index], weights[actual_index])
        discount = DISCOUNT[:len(repeated)]
        if not len(discount):
            return np.nan
        ideal = np.sort(repeated)[::-1][:100] @ discount
        random = repeated.mean() * discount.sum()
        if ideal <= 0 or random / ideal >= 1 - 1e-9:
            return np.nan
        return (repeated[:100] @ discount - random) / (ideal - random)

    def evaluate(self, predictions):
        frame = predictions.loc[self.ids]
        order = np.argsort(-frame["score"].to_numpy(), kind="stable")
        cost = np.where(frame["decision"].eq("放行"), self.allow, self.reject)
        numerator = self.weights @ (self.floor - cost)
        decision = np.maximum(0, np.divide(numerator, self.cost_spans,
                                          out=np.zeros(REPLICATES), where=self.cost_spans > 0))
        total = np.empty(REPLICATES)
        cold_scores = np.empty(REPLICATES)
        for i, weight in enumerate(self.weights):
            ndcgs = [self.normalized(order, members, weight) for members in self.metrics[i]]
            ndcg = np.nanmean(ndcgs) if np.isfinite(ndcgs).any() else 0.0
            cold = self.normalized(order, self.cold, weight)
            if np.isfinite(cold):
                ndcg = 0.8 * ndcg + 0.2 * cold
            cold_scores[i] = cold if np.isfinite(cold) else 0.0
            total[i] = 0.6 * ndcg + 0.4 * decision[i]
        return {"total": total.tolist(), "cold_ndcg_adj": cold_scores.tolist(),
                "decision_increment": decision.tolist()}
