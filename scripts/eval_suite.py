#!/usr/bin/env python3
"""Run the official evaluator against the four frozen M1 validation views."""

import argparse
import csv
import importlib.util
import json
from hashlib import sha256
from pathlib import Path
import sys

from view_data import VIEWS, build_lag2, build_official, check_window, make_readonly, run_logged

ROOT = Path(__file__).resolve().parents[1]
VAL_VIEWS = ("Val-Std", "Val-Lag2", "Val-B03", "Val-B04")
BOOTSTRAP_PLAN = {"unit": "shop_id", "replicates": 200, "status": "deferred_to_M2"}


def load_official(official, name):
    spec = importlib.util.spec_from_file_location(f"official_{name}", official / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_json(path, result):
    with path.open("w", encoding="utf-8", newline="\n") as file:
        json.dump(result, file, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
        file.write("\n")


def prepare(official, work):
    work.mkdir(parents=True, exist_ok=False)
    builder = load_official(official, "make_local_datadir")
    summaries = {}
    for view in VIEWS:
        dest = work / view
        build_official(official, view, dest, work / "logs" / f"build-{view}.log", builder)
        summaries[view] = check_window(view, dest, builder)
    lag2 = build_lag2(work)
    summaries["Val-Lag2"] = check_window("Val-Lag2", work / "Val-Lag2", builder)
    for view in (*VAL_VIEWS, "Public"):
        make_readonly(work / view)
    for path in sorted(work.glob("*_truth.csv")):
        path.chmod(0o444)
    write_json(work / "views.json", {"views": summaries, "lag2_integrity": lag2})
    print(f"Built four official validation windows and Public B06; {work / 'views.json'}")


def load_view(evaluate, work, view):
    data = work / view
    truth_rows = evaluate.read_csv(work / f"{view}_truth.csv")
    truth = {row["item_id"]: row["tier"] for row in truth_rows}
    items = evaluate.read_csv(data / "test.csv")
    warm = {row["shop_id"] for row in evaluate.read_csv(data / "train.csv")}
    group = {row["item_id"]: row.get("shop_main_cate") or "ALL" for row in items}
    is_cold = {row["item_id"]: bool(row["shop_id"]) and row["shop_id"] not in warm
               for row in items}
    floor = evaluate.floor_decisions(items)
    if set(truth) != set(floor):
        raise RuntimeError(f"Official floor misses rows in {view}")
    return truth, items, group, is_cold, floor


def score_submission(official, evaluate, work, view, pred, log):
    data = work / view
    truth, _, group, is_cold, floor = load_view(evaluate, work, view)
    run_logged(
        [sys.executable, "-B", str(official / "evaluate.py"), "--pred", str(pred),
         "--truth", str(work / f"{view}_truth.csv"), "--items", str(data / "test.csv"),
         "--train", str(data / "train.csv")],
        log,
    )
    rows = evaluate.read_csv(pred)
    scores = {row["item_id"]: float(row["score"]) for row in rows}
    decisions = {row["item_id"]: row["decision"] for row in rows}
    # Reuse the official metrics and full-precision report result for Score_CV.
    from contextlib import redirect_stdout
    from io import StringIO

    with redirect_stdout(StringIO()):
        total = evaluate.report(truth, scores, decisions, group, is_cold=is_cold, floor_dec=floor)
    loss, increment, raw, _, floor_loss, _, below = evaluate.eval_decision(truth, decisions, scores, floor)
    cold = evaluate.eval_cold(truth, scores, is_cold)
    macro, _, _, _ = evaluate.eval_stratified(truth, scores, group)
    return {
        "total": total, "macro_ndcg_adj": macro, "cold_ndcg_adj": cold[3] if cold else None,
        "decision_increment": increment, "decision_raw": raw, "average_loss": loss,
        "floor_loss": floor_loss, "below_floor": below, "rows": len(rows),
        "submission_sha256": sha256(pred.read_bytes()).hexdigest(),
    }


def check_floor(official, evaluate, work):
    out = work / "floor"
    out.mkdir(exist_ok=True)
    _, items, _, _, floor = load_view(evaluate, work, "Val-Std")
    pred = out / "Val-Std.csv"
    with pred.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(("item_id", "score", "decision"))
        writer.writerows((row["item_id"], f"{float(floor[row['item_id']] == '放行'):.8f}",
                          floor[row["item_id"]]) for row in items)
    report = score_submission(official, evaluate, work, "Val-Std", pred, out / "official.log")
    write_json(out / "result.json", report)
    if report["decision_increment"] != 0.0 or report["average_loss"] != report["floor_loss"]:
        raise RuntimeError("Official single-field floor failed exact zero check")
    print(f"Official single-field floor decision increment = {report['decision_increment']:.4f}")


def run_views(official, evaluate, work, run_dir):
    results = {}
    for view in VAL_VIEWS:
        data, pred = work / view, run_dir / f"{view}.csv"
        run_logged([sys.executable, "-B", str(ROOT / "predict.py"), "--data-dir", str(data),
                    "--out", str(pred)], run_dir / f"{view}.predict.log")
        run_logged([sys.executable, "-B", str(official / "validate_submission.py"),
                    "--pred", str(pred), "--items", str(data / "test.csv")],
                   run_dir / f"{view}.validate.log")
        results[view] = score_submission(official, evaluate, work, view, pred,
                                         run_dir / f"{view}.official.log")
    score_cv = 0.3 * results["Val-Std"]["total"] + 0.7 * results["Val-Lag2"]["total"]
    return {"views": results, "score_cv": score_cv, "bootstrap": BOOTSTRAP_PLAN}


def evaluate_views(official, evaluate, work, run_dir):
    run_dir.mkdir(parents=True, exist_ok=False)
    ablation = work.parent / "ablation_log.jsonl"
    record = {"experiment": run_dir.name, "run_dir": str(run_dir)}
    try:
        result = run_views(official, evaluate, work, run_dir)
        write_json(run_dir / "result.json", result)
        record.update(status="passed", **result)
    except (OSError, ValueError, RuntimeError) as error:
        record.update(status="failed", error=str(error))
        raise
    finally:
        with ablation.open("a", encoding="utf-8") as file:
            file.write(json.dumps(record, sort_keys=True, allow_nan=False) + "\n")
    results = result["views"]
    for view, metrics in results.items():
        print(f"{view} total={metrics['total']:+.8f} decision_increment={metrics['decision_increment']:.8f}")
    print(f"Score_CV={result['score_cv']:+.8f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--official", type=Path, default=ROOT / "data/raw/official")
    parser.add_argument("--work-dir", type=Path, default=ROOT / "data/experiments/m1")
    parser.add_argument("--run-name", default="m1-static")
    parser.add_argument("action", choices=("prepare", "floor", "evaluate"))
    args = parser.parse_args()
    official, work = args.official.resolve(), args.work_dir.resolve()
    if args.action == "prepare":
        prepare(official, work)
        return
    evaluate = load_official(official, "evaluate")
    if args.action == "floor":
        check_floor(official, evaluate, work)
    else:
        if Path(args.run_name).name != args.run_name or args.run_name in {"", ".", ".."}:
            parser.error("expected a single directory name for --run-name")
        evaluate_views(official, evaluate, work, work / "runs" / args.run_name)


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    main()
