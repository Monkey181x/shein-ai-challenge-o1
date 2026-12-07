"""Feature and head ablations share a train-only, time-windowed implementation."""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .calibration import apply_calibration, calibrate
from .design import COLD_EXCLUSIONS, Design
from .ensemble import ROUNDS, GroupEnsemble
from .models import StaticClassifier, decision_margin, ranking_score
from .ranking import align, fit_ranker, fit_weights, merge_ranking
from .routing_search import blend_expert, tune_pure_weight, PURE_WEIGHTS
from .config import TIERS


@dataclass(frozen=True)
class Candidate:
    features: int
    xgb: bool = False
    rank: bool = False
    aligned: bool = False
    expert: bool = False
    temperature: bool = False
    static_m1: bool = False
    cold_training_weight: float = 1.0
    cold_focused_router: bool = False
    compact: bool = False
    light_expert: bool = False
    pure_weight: float = 0.50
    tune_cold: bool = False


CANDIDATES = {
    "m1": Candidate(0, static_m1=True),
    "f1": Candidate(1),
    "f2": Candidate(2),
    "f3": Candidate(3),
    "f4": Candidate(4),
    "f5": Candidate(5),
    "lgb-xgb": Candidate(5, xgb=True),
    "dual": Candidate(5, xgb=True, rank=True),
    "aligned": Candidate(5, xgb=True, rank=True, aligned=True),
    "expert": Candidate(5, xgb=True, rank=True, aligned=True, expert=True),
    "calibrated": Candidate(5, xgb=True, rank=True, aligned=True, expert=True, temperature=True),
    "cold-balanced": Candidate(5, xgb=True, rank=True, aligned=True, expert=True, temperature=True,
                               cold_training_weight=3.0),
    "cold-focused": Candidate(5, xgb=True, rank=True, aligned=True, expert=True, temperature=True,
                              cold_training_weight=3.0, cold_focused_router=True),
    "compact": Candidate(5, xgb=True, rank=True, aligned=True, expert=True, temperature=True, compact=True),
    "compact-focused": Candidate(5, xgb=True, rank=True, aligned=True, expert=True, temperature=True,
                                 cold_training_weight=3.0, cold_focused_router=True, compact=True),
}
FOLLOWUP_CANDIDATES = {}
for base, use_xgb in (("lgb", False), ("pair", True)):
    for share in PURE_WEIGHTS:
        FOLLOWUP_CANDIDATES[f"light-{base}-p{round(share * 100)}"] = Candidate(
            5, xgb=use_xgb, light_expert=True, pure_weight=share
        )
    FOLLOWUP_CANDIDATES[f"light-{base}-tuned"] = Candidate(
        5, xgb=use_xgb, light_expert=True, tune_cold=True
    )


def named_candidate(name):
    return CANDIDATES[name] if name in CANDIDATES else FOLLOWUP_CANDIDATES[name]


def classifier(key, compact):
    if key == "light":
        return GroupEnsemble("lgb", rounds=60, max_bin=63)
    rounds = (60 if key == "expert" else 88) if compact else (90 if key == "expert" else ROUNDS)
    return GroupEnsemble("xgb" if key == "xgb" else "lgb", rounds=rounds,
                         max_bin=63 if compact else None)


class Fold:
    def __init__(self, train, test, side, features, routing):
        self.design = Design(train, test, side, upto=features, routing=routing)
        self.cache = {}
        self.explainable = {}

    def head(self, key, features, explain=None, cold_training_weight=1.0, compact=False):
        cache_key = (key, features, cold_training_weight, compact)
        if cache_key in self.cache and explain is None:
            return self.cache[cache_key]
        train, test = self.design.matrices(features)
        labels = self.design.train
        if key == "m1":
            estimator = StaticClassifier().fit(train, labels["tier"])
            out = estimator.probabilities(test)
        elif key == "rank":
            estimator = fit_ranker(train, labels, compact=compact)
            out = estimator.predict(test, num_threads=1)
        else:
            weights = None
            if key == "light":
                excluded = [col for col in train if col in COLD_EXCLUSIONS or col.startswith("te_supplier_")]
                train, test = train.drop(columns=excluded), test.drop(columns=excluded)
            elif key == "expert":
                excluded = [col for col in COLD_EXCLUSIONS if col in train.columns]
                train, test = train.drop(columns=excluded), test.drop(columns=excluded)
                if cold_training_weight != 1.0:
                    first_seen = labels.groupby("shop_id", sort=True)["batch_index"].transform("min")
                    weights = np.where(labels["batch_index"].eq(first_seen), cold_training_weight, 1.0)
                    weights /= weights.mean()
            estimator = classifier(key, compact)
            estimator.fit(train, labels, weights)
            out = estimator.probabilities(test)
        self.cache[cache_key] = out
        if explain is not None:
            self.explainable[key] = (estimator, test)
            return out, estimator.contributions(test.loc[explain]), list(test.columns)
        return out


class Experiment:
    def __init__(self, train, test, side, candidates, build_temporal=True):
        if train.empty:
            raise ValueError("No eligible labels for this test batch")
        upto = max(candidate.features for candidate in candidates)
        routing = any(candidate.rank or candidate.light_expert for candidate in candidates)
        self.target = Fold(train, test, side, upto, routing)
        self.time = []
        if build_temporal and any(c.xgb or c.rank or c.temperature or c.tune_cold for c in candidates):
            for time_cut in (4, 5):
                prior = train.loc[train["batch_index"] < time_cut]
                validation = train.loc[train["batch_index"] == time_cut]
                if not prior.empty and not validation.empty:
                    self.time.append((time_cut, Fold(prior, validation, side, upto, routing)))

    def time_calibration(self, candidate):
        f = candidate.features
        predictions = []
        for batch, fold in self.time:
            if not (candidate.xgb or candidate.temperature or candidate.rank or candidate.tune_cold):
                break
            items = fold.design.test
            predictions.append((self.candidate_head(candidate, fold, "lgb"),
                                self.candidate_head(candidate, fold, "xgb") if candidate.xgb else None,
                                items["fulfillment_mode"].to_numpy(),
                                pd.Categorical(items["tier"], categories=TIERS).codes, f"B{batch:02d}"))
        weight, temperatures, diagnostics = calibrate(predictions, candidate.xgb, candidate.temperature)
        diagnostics.update(lgb_weight=weight, temperatures=temperatures)
        routing = []
        if candidate.rank:
            for (_, fold), (lgb_oof, xgb_oof, mode, _, _) in zip(self.time, predictions):
                p_oof = apply_calibration(lgb_oof, xgb_oof, mode, weight, temperatures)
                routing.append((self.ranking_heads(candidate, fold, ranking_score(p_oof)),
                                fold.design.routes(), fold.design.test))
        weights = fit_weights(routing, candidate.expert, candidate.cold_focused_router) if candidate.rank else None
        if candidate.tune_cold:
            for (_, fold), (lgb_oof, xgb_oof, mode, _, _) in zip(self.time, predictions):
                p_oof = apply_calibration(lgb_oof, xgb_oof, mode, weight, temperatures)
                routing.append((ranking_score(p_oof), ranking_score(self.candidate_head(candidate, fold, "light")),
                                fold.design.routes(), fold.design.test))
        return weight, temperatures, diagnostics, weights, routing

    @staticmethod
    def candidate_head(candidate, fold, key, explain=None):
        return fold.head(key, candidate.features, explain, compact=candidate.compact,
                         cold_training_weight=candidate.cold_training_weight if key == "expert" else 1.0)

    def predict(self, candidate, explain=None):
        f = candidate.features
        weight, temperatures, diagnostics, weights, routing = self.time_calibration(candidate)
        lgb_name = "m1" if candidate.static_m1 else "lgb"
        lgb = self.candidate_head(candidate, self.target, lgb_name, explain)
        if explain is not None:
            lgb, attr, columns = lgb
        xgb = self.candidate_head(candidate, self.target, "xgb") if candidate.xgb else None
        target = self.target.design.test
        p = apply_calibration(lgb, xgb, target["fulfillment_mode"], weight, temperatures) if (
            candidate.xgb or candidate.temperature
        ) else lgb
        margin = decision_margin(p)
        expected = ranking_score(p)
        ranking = expected
        if candidate.rank:
            routes = self.target.design.routes()
            heads = self.ranking_heads(candidate, self.target, expected)
            ranking = merge_ranking(heads, routes, weights)
            diagnostics.update(route_weights=weights.tolist(), route_counts=np.bincount(routes, minlength=4).tolist())
        if candidate.light_expert:
            routes = self.target.design.routes()
            pure = candidate.pure_weight
            if candidate.tune_cold:
                pure, history = tune_pure_weight(routing)
                diagnostics["pure_weight_fold_cells"] = history
            expert = ranking_score(self.candidate_head(candidate, self.target, "light"))
            ranking = blend_expert(expected, expert, routes, pure)
            diagnostics.update(light_pure_weight=pure, route_counts=np.bincount(routes, minlength=4).tolist())
        result = pd.DataFrame({"score": ranking, "decision": np.where(margin >= 0, "放行", "驳回")},
                              index=target.index)
        diagnostics["dense_features"] = int(self.target.design.matrices(f)[0].shape[1])
        outcomes = {"submission": result, "probabilities": p, "margin": margin, "expected": expected,
                    "diagnostics": diagnostics}
        if candidate.light_expert:
            outcomes["light_expected"] = expert
        if explain is not None:
            outcomes.update(contributions=attr, attribution_names=columns)
        return outcomes

    def explain_margin(self, candidate, outcomes, indices, explain):
        key = "m1" if candidate.static_m1 else "lgb"
        lgb, test = self.target.explainable[key]
        test = test.loc[explain]
        target = self.target.design.test
        positions = target.index.get_indexer(explain)
        xgb = classifier("xgb", candidate.compact).fit(
            self.target.design.matrices(candidate.features)[0], self.target.design.train
        ) if candidate.xgb else None
        diagnostics = outcomes["diagnostics"]
        result = {}
        for column in sorted(indices):
            masked = test.copy()
            masked[column] = masked[column].where(np.zeros(len(test), dtype=bool))
            probabilities = lgb.probabilities(masked)
            if xgb is not None or candidate.temperature:
                probabilities = apply_calibration(
                    probabilities, xgb.probabilities(masked) if xgb is not None else None,
                    target.loc[explain, "fulfillment_mode"], diagnostics["lgb_weight"],
                    diagnostics["temperatures"],
                )
            result[column] = outcomes["margin"][positions] - decision_margin(probabilities)
        return result

    @staticmethod
    def ranking_heads(candidate, fold, expected):
        raw = Experiment.candidate_head(candidate, fold, "rank")
        score_rank = align(raw, expected, fold.design.test, candidate.aligned)
        cold = ranking_score(Experiment.candidate_head(candidate, fold, "expert")) if candidate.expert else expected
        return np.column_stack([cold, expected, score_rank])
