"""Reproducible input perturbations for O1 clean-room acceptance."""

import csv
from pathlib import Path
import random
import shutil

from view_data import make_readonly


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        rows = list(reader)
        return reader.fieldnames, rows


def write(path, columns, rows):
    if path.exists():
        path.chmod(0o644)
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def clone(source, dest):
    dest.mkdir(parents=True, exist_ok=False)
    for name in sorted(("train.csv", "test.csv", "shop.csv", "shop_hist_monthly.csv",
                        "category_trend.csv", "cost_matrix.csv")):
        if (source / name).is_file():
            shutil.copyfile(source / name, dest / name)


def create_shuffle(source, dest):
    clone(source, dest)
    path = dest / "test.csv"
    cols, rows = read(path)
    original = [row["item_id"] for row in rows]
    random.Random(42).shuffle(rows)
    if original == [row["item_id"] for row in rows]:
        raise ValueError("Shuffle did not actually change order")
    write(path, cols, rows)
    make_readonly(dest)


def create_future(source, dest):
    clone(source, dest)
    for name, spike in (
        ("shop_hist_monthly.csv", {"cum_sku": "900000", "hit_rate_band": "95%-100%", "gmv_band": "10"}),
        ("category_trend.csv", {"demand_index": "900000", "supply_count": "1000000"}),
    ):
        path = dest / name
        cols, rows = read(path)
        maximum = max(row["batch"] for row in rows)
        added = [dict(row, **spike, batch="B99") for row in rows if row["batch"] == maximum]
        if not added:
            raise ValueError("Expected nonempty future perturbation")
        write(path, cols, rows + added)
    make_readonly(dest)


def create_b07(source, dest):
    clone(source, dest)
    path = dest / "test.csv"
    cols, items = read(path)
    for item in items:
        item["listing_batch"] = "B07"
    items[0].update(item_id="M2-SYNTHETIC-NEW", shop_id="M2-NEW-SHOP", supplier_id="M2-NEW-SUPPLIER",
                    cate_code="M2-NEW-CATEGORY", shop_main_cate="M2 New Category")
    write(path, cols, items)
    path = dest / "shop.csv"
    cols, shops = read(path)
    shop = dict.fromkeys(cols, "")
    shop.update(shop_id="M2-NEW-SHOP", register_batch="B07", main_category="M2 New Category",
                fulfillment_mode=items[0]["fulfillment_mode"])
    write(path, cols, shops + [shop])
    path = dest / "shop_hist_monthly.csv"
    cols, history = read(path)
    frozen = [dict(row, batch="B07") for row in history if row["batch"] == "B06"]
    if not frozen or any(row["batch"] >= "B07" for row in history):
        raise ValueError("B07 fixture requires a B06-truncated source")
    write(path, cols, history + frozen)
    # Existing categories intentionally lack B07 trend rows; new category has no trend whatsoever.
    make_readonly(dest)


def by_id(path: Path):
    _, rows = read(path)
    return {row["item_id"]: (row["score"], row["decision"]) for row in rows}
