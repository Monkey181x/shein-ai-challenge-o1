"""Managed text morphology and strictly temporal OOF linear features."""

import unicodedata

import numpy as np
import pandas as pd
from scipy.sparse import hstack
from sklearn.feature_extraction.text import CountVectorizer, TfidfTransformer
from sklearn.linear_model import LogisticRegression, Ridge

from .config import GAIN, SEED, TIERS

SHAPE = ("txt_chars", "txt_terms", "txt_mean_chars")
OOS = (*("txt_p_" + tier for tier in TIERS), "txt_exp_gain")


def tokens(text):
    return text.split(";")


def normalize(text):
    return ";".join(term.strip() for term in unicodedata.normalize("NFKC", text).split(";")
                    if term.strip())


def matrices(prior, target, char):
    minimum, maximum = (10, 4000) if char else (5, 3000)
    options = {"analyzer": "char", "ngram_range": (2, 3)} if char else {"analyzer": tokens}
    counts = CountVectorizer(min_df=minimum, dtype=np.float64, **options)
    try:
        counts_train = counts.fit_transform(prior)
    except ValueError as error:
        if "no terms remain" in str(error).lower() or "empty vocabulary" in str(error).lower() or (
            "max_df corresponds" in str(error).lower()
        ):
            return None
        raise
    word_names = counts.get_feature_names_out()
    totals = np.asarray(counts_train.sum(axis=0)).ravel()
    ranked = sorted(range(len(word_names)), key=lambda i: (-totals[i], word_names[i]))[:maximum]
    selected = sorted(ranked, key=lambda i: word_names[i])
    transformer = TfidfTransformer()
    return (transformer.fit_transform(counts_train[:, selected]),
            transformer.transform(counts.transform(target)[:, selected]))


def temporal_prediction(prior, labels, target):
    labels = pd.Categorical(labels, categories=TIERS).codes
    pieces = [piece for char in (False, True) if (piece := matrices(prior, target, char)) is not None]
    if not pieces:
        return None
    xtrain, xtest = (hstack(block, format="csr") for block in zip(*pieces))
    result = np.zeros((len(target), len(OOS)))
    classes = np.unique(labels)
    if len(classes) == 1:
        result[:, classes[0]] = 1
    else:
        logistic = LogisticRegression(C=0.5, solver="lbfgs", random_state=SEED, max_iter=250)
        logistic.fit(xtrain, labels)
        result[:, logistic.classes_] = logistic.predict_proba(xtest)
    ridge = Ridge(alpha=10.0, solver="lsqr")
    ridge.fit(xtrain, np.asarray(GAIN)[labels] / 15)
    result[:, -1] = np.clip(ridge.predict(xtest), 0, 1)
    return result


def text_features(train, items):
    managed = items.loc[items["fulfillment_mode"].eq("全托管"), "attr_vals"].map(normalize)
    managed = managed.loc[managed.ne("")]
    frame = pd.DataFrame(np.nan, index=items.index, columns=[*SHAPE, *OOS])
    count = managed.map(lambda value: len(tokens(value)))
    length = managed.str.len() - count + 1
    applicable = items.loc[managed.index, "batch_index"].gt(1)
    frame.loc[managed.index, "txt_chars"] = length.where(applicable)
    frame.loc[managed.index, "txt_terms"] = count.where(applicable)
    frame.loc[managed.index, "txt_mean_chars"] = (length / count).where(applicable)
    for batch, rows in items.loc[managed.index].groupby("batch_index", sort=True):
        prior = train.loc[(train["batch_index"] < batch) & train.index.isin(managed.index)]
        if prior.empty:
            continue
        predictions = temporal_prediction(managed.loc[prior.index], prior["tier"], managed.loc[rows.index])
        if predictions is not None:
            frame.loc[rows.index, list(OOS)] = predictions
    return frame
