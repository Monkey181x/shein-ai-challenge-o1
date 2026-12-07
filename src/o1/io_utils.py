"""Schema-limited reads and deterministic submission formatting."""

import csv
import re

import numpy as np
import pandas as pd

from .config import TIERS
from .features import INPUT_COLUMNS


def read_items(path, labeled=False):
    columns = ("item_id", "listing_batch", *INPUT_COLUMNS)
    if labeled:
        columns += ("tier",)
    frame = pd.read_csv(path, encoding="utf-8-sig", usecols=list(columns),
                        dtype=str, keep_default_na=False)
    frame = frame.loc[:, list(columns)]
    frame["item_id"] = frame["item_id"].str.strip()
    if frame["item_id"].eq("").any() or frame["item_id"].duplicated().any():
        raise ValueError(f"Empty or duplicate item_id in {path.name}")
    if labeled and not frame["tier"].isin(TIERS).all():
        raise ValueError("Invalid training tier")
    batch = frame["listing_batch"].str.strip()
    if not batch.map(lambda value: bool(re.fullmatch(r"B[0-9]+", value))).all():
        raise ValueError(f"Invalid listing_batch in {path.name}")
    frame["batch_index"] = batch.str[1:].astype(int)
    for field in ("shop_id", "supplier_id", "supplier_region", "cate_code"):
        frame[field] = frame[field].str.strip()
    return frame.set_index("item_id")


def read_side(path, columns, optional=False):
    if optional and not path.is_file():
        return pd.DataFrame(columns=columns)
    frame = pd.read_csv(path, encoding="utf-8-sig", dtype=str,
                        usecols=list(columns), keep_default_na=False).loc[:, list(columns)]
    for field in columns:
        frame[field] = frame[field].str.strip()
    if "batch" in columns:
        batch = frame["batch"].str.extract(r"^B([0-9]+)$", expand=False)
        if batch.isna().any():
            raise ValueError(f"Invalid snapshot batch in {path.name}")
        frame["batch_index"] = batch.astype(int)
    return frame


def write_submission(path, outcomes):
    scores = outcomes["score"].to_numpy()
    if not np.isfinite(scores).all() or not ((scores >= 0) & (scores <= 1)).all():
        raise ValueError("Invalid score generated")
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(("item_id", "score", "decision"))
        writer.writerows((item, f"{score:.8f}", decision)
                         for item, score, decision in outcomes.itertuples(name=None))
