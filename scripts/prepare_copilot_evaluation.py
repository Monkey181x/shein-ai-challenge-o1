#!/usr/bin/env python3
"""Plan and dry-run M3, then verify participant and H2 data after M2 freezes."""

import argparse
import csv
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from copilot.cases import BUNDLES, Cases, IDS
from copilot.evaluation import H2_IDS, approve_release, h2_inventory, h2_predictions, h2_result, h2_truth
from copilot.evaluation import participant_plan, participant_summary, prediction_binding, validate_seal
from copilot.evidence import ledgers, verify
from copilot.ledger import canonical, utcnow
from copilot.macro import query_for
from copilot.review import ReviewSession


def output(value, path=None):
    encoded = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    if path is None:
        print(encoded, end="")
    else:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())


def dry_run(cases, log_dir):
    audit, evidence = ledgers(log_dir)
    if audit.records() or evidence.records():
        raise ValueError("choose an empty dry-run log directory")
    with patch("urllib.request.urlopen", side_effect=AssertionError("dry-run attempted network")) as network:
        session = ReviewSession(cases, audit, evidence, "simulated", offline=True)
        for index, case in enumerate(IDS):
            session.apply("open", case, {})
            initial = "放行" if index % 2 == 0 else "驳回"
            final = initial
            if index < 25:
                session.apply("stance", case, {"decision": initial})
                session.apply("macro", case, {})
                session.apply("question", case, {"question": "复核店铺评分"})
                if index < 7:
                    final = "驳回" if initial == "放行" else "放行"
            session.apply("review", case, {"decision": final, "reason": "R12"})
        assert not network.called
    totals = verify(cases, audit, evidence)
    checked = totals["runs"]["simulated"]
    assert (checked["unique_blind_cases"], checked["unique_completed_with_question"],
            checked["unique_changes_after_question"]) == (40, 25, 7)
    assert totals["runs"]["buyer"]["completed_interactions"] == 0
    attested = participant_summary(cases, audit, evidence, [])
    assert not attested["thresholds_met"]
    refs = {"a" * 64: dict(query=query_for("服饰鞋包"), signal_direction="positive", failure=None),
            "b" * 64: dict(query=query_for("服饰鞋包"), signal_direction="negative", failure=None)}
    mock_rows, truth = [], {}
    for i, alias in enumerate(H2_IDS):
        same = i < 50
        positive = i % 2 == 0
        mock_rows.append(dict(sample_id=alias, main_cate="服饰鞋包", internal_margin=-0.08 if positive else 0.08,
                              macro_ref=("a" if positive else "b") * 64,
                              fit_window="held_out_same_batch_replay" if same else "strictly_prior_batch"))
        truth[alias] = ("S" if positive else "D", "B01" if same else "B02")
    model = "synthetic-h2"
    raw = canonical(dict(schema="h2-blind-v1", model_version=model, rows=mock_rows))
    packet = h2_predictions(json.loads(raw), model, refs)
    binding = prediction_binding(raw, b"synthetic-release-record", packet)
    with tempfile.TemporaryDirectory() as directory:
        temp = Path(directory)
        seal = temp / "seal.json"
        output({"sealed_at": utcnow(), **binding}, seal)
        validate_seal(json.loads(seal.read_bytes()), binding)
        try:
            validate_seal(json.loads(seal.read_bytes()), prediction_binding(raw + b" ", b"synthetic-release-record", packet))
        except ValueError:
            pass
        else:
            raise AssertionError("changed packet accepted after seal")
        with (temp / "human_review_sample.csv").open("w", newline="") as source:
            writer = csv.writer(source)
            writer.writerow(["item_id"])
            writer.writerows([[f"synthetic-{alias}"] for alias in H2_IDS])
        with (temp / "train.csv").open("w", newline="") as source:
            writer = csv.writer(source)
            writer.writerow(["item_id", "tier", "listing_batch"])
            writer.writerows([[f"synthetic-{alias}", *truth[alias]] for alias in H2_IDS])
        result = h2_result(packet, h2_truth(temp), refs)
    assert (result["strata"]["strict_prior"]["n"], result["strata"]["b01_same_batch"]["n"]) == (150, 50)
    return {"phase": "synthetic_dry_run", "counts_towards_formal_evidence": False,
            "network_calls": network.call_count, "official_inventory_count_only": len(h2_inventory(cases.official)),
            "simulated_capture": checked, "actual_humans": attested,
            "synthetic_h2_check": {"rows": result["strata"]["all_200"]["n"],
                                   "strict_prior": result["strata"]["strict_prior"]["n"],
                                   "b01_same_batch": result["strata"]["b01_same_batch"]["n"],
                                   "sealed_packet_and_tamper_rejection": True,
                                   "fixture_expected_direction_and_ci": result["supports_h2"]}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--bundle", choices=BUNDLES, default=BUNDLES[1])
    parser.add_argument("--log-dir", type=Path)
    parser.add_argument("--freeze-record", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan")
    plan.add_argument("--participants", type=int, default=4)
    plan.add_argument("--seed", type=int, default=42)
    plan.add_argument("--out", type=Path)
    commands.add_parser("dry-run")
    human = commands.add_parser("participants")
    human.add_argument("--attestations", type=Path)
    human.add_argument("--out-template", type=Path)
    human.add_argument("--participants", type=int, default=4)
    human.add_argument("--seed", type=int, default=42)
    for name in ("h2-seal", "h2-evaluate"):
        command = commands.add_parser(name)
        command.add_argument("--predictions", type=Path, required=True)
        command.add_argument("--seal", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "plan":
            output(participant_plan(args.seed, args.participants), args.out)
            return 0
        if args.log_dir is None:
            parser.error("an explicit local --log-dir is required")
        if args.command != "dry-run" and (args.bundle not in {"replay_bundle_v1.json", "replay_bundle.json"} or args.freeze_record is None):
            parser.error("formal operations require the frozen bundle and matching --freeze-record")
        cases = Cases(args.data_dir, args.bundle, load_history=args.command == "dry-run")
        if args.command == "dry-run":
            if cases.stage == "final":
                parser.error("run the dry test with a provisional bundle")
            output(dry_run(cases, args.log_dir))
            return 0
        release = approve_release(cases, args.freeze_record)
        audit, evidence = ledgers(args.log_dir)
        if args.command == "participants":
            if bool(args.attestations) == bool(args.out_template):
                parser.error("choose one of --attestations or --out-template")
            if args.attestations:
                output(participant_summary(cases, audit, evidence, json.loads(args.attestations.read_bytes())))
            else:
                verify(cases, audit, evidence)
                planned = {row["case_id"]: row["participant"]
                           for row in participant_plan(args.seed, args.participants)["assignments"]}
                output([dict(review_sha256=row["sha256"], participant=planned[row["event"]["case_id"]],
                             observed=False, change_cause="unclear") for row in audit.records()
                        if row["event"]["run_kind"] == "buyer" and row["event"]["event_type"] == "review"],
                       args.out_template)
            return 0
        evidence_rows = {row["sha256"]: row["event"] for row in evidence.records()}
        raw = args.predictions.read_bytes()
        rows = h2_predictions(json.loads(raw), release["model_version"], evidence_rows)
        binding = prediction_binding(raw, args.freeze_record.read_bytes(), rows)
        if args.command == "h2-seal":
            output({"sealed_at": utcnow(), **binding}, args.seal)
        else:
            seal = json.loads(args.seal.read_bytes())
            validate_seal(seal, binding)
            output({"phase": "frozen_h2", "sealed_at": seal["sealed_at"],
                    **h2_result(rows, h2_truth(cases.official), evidence_rows)})
    except (AssertionError, OSError, ValueError, TypeError, KeyError, OverflowError):
        print("评估操作未完成。请核对冻结记录、输入结构与本地证据链。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
