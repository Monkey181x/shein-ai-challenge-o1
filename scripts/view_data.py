"""Build exact validation windows with the official data-directory builder."""

import csv
from hashlib import sha256
from io import StringIO
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

VIEWS = {"Val-Std": "B05", "Val-B03": "B03", "Val-B04": "B04", "Public": "B06"}
HISTORY = "shop_hist_monthly.csv"
COLD = {"cum_sku": "0", "hit_rate_band": "无历史", "gmv_band": "0"}


def run_logged(command, log):
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w", encoding="utf-8") as file:
        result = subprocess.run(command, stdout=file, stderr=subprocess.STDOUT, check=False)
        file.write(f"\nexit={result.returncode}\n")
    if result.returncode:
        raise RuntimeError(f"Exit {result.returncode}; see {log}")


def build_official(official, view, dest, log, builder):
    batch = VIEWS[view]
    mode = "public" if view == "Public" else "val"
    command = [sys.executable, "-B", str(official / "make_local_datadir.py"),
               "--out", str(dest), "--mode", mode, "--val-batch", batch]
    if batch in {"B05", "B06"}:
        run_logged(command + ["--src", str(official)], log)
        return
    # The official builder selects validation rows >= cutoff. Cap its source
    # first so the validation window is exactly one batch.
    with TemporaryDirectory(prefix=".source-", dir=dest.parent) as tmp:
        source = Path(tmp)
        cols, rows = builder.read_csv(official / "train.csv")
        builder.write_csv(source / "train.csv", cols,
                          [row for row in rows if row["listing_batch"] <= batch])
        for name in builder.STATIC:
            if (official / name).is_file():
                (source / name).symlink_to(official / name)
        run_logged(command + ["--src", str(source)], log)


def history_lines(path):
    with path.open(encoding="utf-8", newline="") as file:
        lines = file.readlines()
    rows = list(csv.DictReader(lines))
    if len(rows) != len(lines) - 1 or any(None in row or None in row.values() for row in rows):
        raise ValueError("Expected one complete CSV record per history line")
    return lines, rows


def copy_row(row, b04):
    return dict(row, **(b04[row["shop_id"]] if row["shop_id"] in b04 else COLD), batch="B05")


def build_lag2(work):
    std, lag = work / "Val-Std", work / "Val-Lag2"
    shutil.copytree(std, lag)
    shutil.copyfile(work / "Val-Std_truth.csv", work / "Val-Lag2_truth.csv")
    lines, rows = history_lines(std / HISTORY)
    b04 = {row["shop_id"]: {key: row[key] for key in COLD}
           for row in rows if row["batch"] == "B04"}
    fields = list(rows[0])
    with (lag / HISTORY).open("w", encoding="utf-8", newline="") as output:
        output.write(lines[0])
        for line, row in zip(lines[1:], rows):
            if row["batch"] != "B05":
                output.write(line)
                continue
            buffer = StringIO(newline="")
            ending = "\r\n" if line.endswith("\r\n") else "\n"
            csv.DictWriter(buffer, fields, lineterminator=ending).writerow(copy_row(row, b04))
            output.write(buffer.getvalue() if line.endswith("\n") else buffer.getvalue().rstrip("\n"))
    new_lines, new_rows = history_lines(lag / HISTORY)
    if len(rows) != len(new_rows) or lines[0] != new_lines[0]:
        raise ValueError("Lag2 changed history header/row count")
    for index, (old, new) in enumerate(zip(rows, new_rows), start=1):
        if old["batch"] != "B05" and lines[index] != new_lines[index]:
            raise ValueError("Lag2 changed earlier history bytes")
        if old["batch"] == "B05" and new != copy_row(old, b04):
            raise ValueError("Lag2 replacement is incorrect")
    for path in sorted(std.iterdir()):
        if path.name != HISTORY and path.read_bytes() != (lag / path.name).read_bytes():
            raise ValueError(f"Lag2 changed {path.name}")
    targets = [row for row in rows if row["batch"] == "B05"]
    unchanged = "".join(line for line, row in zip(new_lines[1:], new_rows) if row["batch"] != "B05")
    return {
        "b01_b04_rows": len(rows) - len(targets),
        "b01_b04_identical_sha256": sha256(unchanged.encode()).hexdigest(),
        "b05_rows": len(targets),
        "b05_changed_rows": sum(1 for old, new in zip(rows, new_rows) if old != new),
        "b05_without_b04_snapshot": sum(1 for row in targets if row["shop_id"] not in b04),
        "std_history_sha256": sha256((std / HISTORY).read_bytes()).hexdigest(),
        "lag2_history_sha256": sha256((lag / HISTORY).read_bytes()).hexdigest(),
    }


def check_window(view, data, builder):
    batch = VIEWS.get(view, "B05")
    train = builder.read_csv(data / "train.csv")[1]
    test = builder.read_csv(data / "test.csv")[1]
    train_batches = sorted({row["listing_batch"] for row in train})
    test_batches = sorted({row["listing_batch"] for row in test})
    expected_train = [f"B{number:02d}" for number in range(1, int(batch[1:]))]
    if train_batches != expected_train or test_batches != [batch]:
        raise ValueError(f"{view}: wrong batch boundaries")
    if "tier" in test[0] or (data / "val_truth.csv").exists():
        raise ValueError(f"{view}: truth in predictor view")
    return {"train_batches": train_batches, "train_rows": len(train),
            "test_batches": test_batches, "test_rows": len(test)}


def make_readonly(directory):
    for path in sorted(directory.rglob("*"), reverse=True):
        path.chmod(0o555 if path.is_dir() else 0o444)
    directory.chmod(0o555)
