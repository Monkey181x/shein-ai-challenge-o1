"""Verify and summarize local evidence and strict dual progress counters."""

import json
import math
from pathlib import Path

from .cases import IDS
from .ledger import Ledger, verify_row_sequence
from .macro import validate_evidence
from .review import CAPTURE_MODES, compare, resolve_removed_feature, validate_audit


DIRECTIONS = ("驳回→放行", "放行→驳回")
LIVE_TARGET = 25
REVERSAL_TARGET = 7
PUBLIC_EVIDENCE_CHAIN = Path(__file__).resolve().parent / "data" / "evidence_chain.jsonl"


def ledgers(directory):
    return Ledger(directory / "audit.jsonl", validate_audit), Ledger(directory / "evidence.jsonl", validate_evidence)


def load_evidence_chain(path):
    audit_raw = []
    evidence_raw = []
    with Path(path).open("rb") as stream:
        for number, line in enumerate(stream, 1):
            try:
                if not line.endswith(b"\n"):
                    raise ValueError
                entry = json.loads(line)
                if not isinstance(entry, dict) or set(entry) != {"ledger", "record"}:
                    raise ValueError
                kind = entry["ledger"]
                if kind == "audit":
                    audit_raw.append(entry["record"])
                elif kind == "evidence":
                    evidence_raw.append(entry["record"])
                else:
                    raise ValueError
            except (TypeError, KeyError, ValueError, OverflowError):
                raise ValueError(f"invalid evidence_chain line {number}") from None
    return (
        verify_row_sequence(audit_raw, validate_audit),
        verify_row_sequence(evidence_raw, validate_evidence),
    )


def read_ledger_rows(target):
    path = Path(target)
    if path.is_file():
        return load_evidence_chain(path)
    if (path.is_dir()
            and not (path / "audit.jsonl").exists()
            and not (path / "evidence.jsonl").exists()
            and (path / "evidence_chain.jsonl").exists()):
        return load_evidence_chain(path / "evidence_chain.jsonl")
    audit, evidence = ledgers(path)
    return audit.records(), evidence.records()


def verify(cases, audit, evidence):
    return verify_records(cases, audit.records(), evidence.records())


def verify_path(cases, target):
    audit_rows, evidence_rows = read_ledger_rows(target)
    return verify_records(cases, audit_rows, evidence_rows)


def progress_summary(cases, audit, evidence):
    return verify(cases, audit, evidence)["dual_progress"]


def progress_summary_path(cases, target):
    return verify_path(cases, target)["dual_progress"]


def _infer_capture_mode(run, value, explicit_mode):
    if explicit_mode is not None:
        return explicit_mode
    if run == "mechanism_replay_40":
        return "mechanism_replay_40"
    if run == "h2_auto_blind":
        return "h2_auto_blind"
    if run == "buyer" and value["live_questions"] > 0:
        return "live_human_api"
    return "offline_replay"


def verify_records(cases, audit_rows, evidence_rows):
    refs = {row["sha256"]: row["event"] for row in evidence_rows}
    state = {}
    sessions = {}
    referenced = set()
    for row in audit_rows:
        event = row["event"]
        kind = event["event_type"]
        case_id = event["case_id"]
        session = event["session"]
        run = event["run_kind"]
        blind = cases.blind(case_id)
        key = (session, case_id)
        try:
            if event["bundle_sha256"] != cases.bundle_sha256 or sessions.setdefault(session, run) != run:
                raise ValueError
            if kind == "open":
                if key in state or event["recommendation"] != compare(blind)["b_decision"]:
                    raise ValueError
                state[key] = dict(
                    run=run,
                    stance=None,
                    questions=0,
                    live_questions=0,
                    review=None,
                    review_mode=None,
                    question_reversed=None,
                    evidence=None,
                    removed=None,
                    initial_recommendation=event["recommendation"],
                    recommendation=event["recommendation"],
                    model_flips=dict.fromkeys(DIRECTIONS, 0),
                )
                continue
            current = state[key]
            if current["review"] is not None:
                raise ValueError
            if kind == "stance":
                if current["stance"] is not None or current["questions"]:
                    raise ValueError
                current["stance"] = event["decision"]
            if kind == "macro":
                ref = event["evidence_sha256"]
                source = refs[ref]
                if (source["query"]["main_cate"] != blind["profile"]["category_group"]
                        or ref in referenced or source["fetched_at"] > event["at"]
                        or event["recommendation"] != compare(blind, source, current["removed"])["b_decision"]):
                    raise ValueError
                referenced.add(ref)
                current.update(evidence=ref, recommendation=event["recommendation"])
            if kind == "question":
                ref = event["evidence_sha256"]
                if ref != current["evidence"] or event["previous_recommendation"] != current["recommendation"]:
                    raise ValueError
                removed = resolve_removed_feature(blind, event["intent"])
                cmp = compare(blind, refs.get(ref), removed)
                if (not all(math.isclose(cmp[k], event[k], rel_tol=1e-12, abs_tol=1e-12) for k in ("a", "b"))
                        or cmp["b_decision"] != event["recommendation"]):
                    raise ValueError
                if event["previous_recommendation"] != event["recommendation"]:
                    direction = f'{event["previous_recommendation"]}→{event["recommendation"]}'
                    current["model_flips"][direction] += 1
                current["questions"] += 1
                if event["llm_status"] == "ok":
                    current["live_questions"] += 1
                current.update(removed=removed, recommendation=event["recommendation"])
            if kind == "review":
                if event["recommendation"] != current["recommendation"]:
                    raise ValueError
                explicit_mode = event.get("mode")
                if explicit_mode == "live_human_api" and (run != "buyer" or current["live_questions"] <= 0):
                    raise ValueError
                if explicit_mode == "mechanism_replay_40" and run != "mechanism_replay_40":
                    raise ValueError
                if explicit_mode == "h2_auto_blind" and run != "h2_auto_blind":
                    raise ValueError
                q_rev = event.get("question_reversed")
                if q_rev is True:
                    has_flip = (
                        (current["stance"] is not None and current["stance"] != event["decision"])
                        or current["initial_recommendation"] != event["decision"]
                    )
                    if current["questions"] <= 0 or not has_flip:
                        raise ValueError
                current["review"] = event["decision"]
                current["review_mode"] = _infer_capture_mode(run, current, explicit_mode)
                current["question_reversed"] = q_rev
        except (KeyError, ValueError):
            raise ValueError(f"inconsistent audit line {row['seq']}") from None

    totals = {}
    for run in ("preflight", "buyer", "simulated", "mechanism_replay_40", "h2_auto_blind"):
        complete = [(case, value) for (_, case), value in state.items()
                    if value["run"] == run and value["review"] is not None]
        independent = {case for case, _ in complete}
        question_cases = {case for case, value in complete if value["questions"]}
        flips = {direction: set() for direction in DIRECTIONS}
        model_flips = {direction: sum(value["model_flips"][direction] for _, value in complete)
                       for direction in DIRECTIONS}
        for case, value in complete:
            if value["questions"] and value["stance"] and value["stance"] != value["review"]:
                direction = f"{value['stance']}→{value['review']}"
                flips[direction].add(case)
        totals[run] = dict(
            completed_interactions=len(complete),
            unique_blind_cases=len(independent),
            blind_cases_missing=[case for case in IDS if case not in independent],
            unique_completed_with_question=len(question_cases),
            unique_changes_after_question=len(set.union(*flips.values())),
            changes_by_direction={direction: len(ids) for direction, ids in flips.items()},
            recommendation_changes=sum(model_flips.values()),
            recommendation_changes_by_direction=model_flips,
        )

    completed_by_mode = {mode: set() for mode in sorted(CAPTURE_MODES)}
    live_cases = set()
    live_reversals = {direction: set() for direction in DIRECTIONS}
    for (_, case), value in state.items():
        if value["review"] is None:
            continue
        mode = value["review_mode"]
        completed_by_mode[mode].add(case)
        if mode != "live_human_api":
            continue
        live_cases.add(case)
        if value["questions"] <= 0:
            continue
        baseline = None
        if value["stance"] is not None and value["stance"] != value["review"]:
            baseline = value["stance"]
        elif value["question_reversed"] is True and value["initial_recommendation"] != value["review"]:
            baseline = value["initial_recommendation"]
        if baseline is not None and value["question_reversed"] is not False:
            direction = f"{baseline}→{value['review']}"
            live_reversals[direction].add(case)

    all_completed = set().union(*completed_by_mode.values()) if completed_by_mode else set()
    reversed_cases = set().union(*live_reversals.values())
    salvage = len(live_reversals["驳回→放行"])
    intercept = len(live_reversals["放行→驳回"])
    dual_progress = {
        "live_human_api_interactions": len(live_cases),
        "live_target": LIVE_TARGET,
        "question_reversal_closures": len(reversed_cases),
        "reversal_target": REVERSAL_TARGET,
        "salvage_reversals": salvage,
        "intercept_reversals": intercept,
        "reversals_by_direction": {direction: len(ids) for direction, ids in live_reversals.items()},
        "live_completed_case_ids": sorted(live_cases),
        "reversed_case_ids": sorted(reversed_cases),
        "all_completed_case_ids": sorted(all_completed),
        "completed_by_mode": {mode: len(ids) for mode, ids in completed_by_mode.items()},
        "completed_case_ids_by_mode": {mode: sorted(ids) for mode, ids in completed_by_mode.items()},
        "thresholds_met": (
            len(live_cases) >= LIVE_TARGET
            and len(reversed_cases) >= REVERSAL_TARGET
            and salvage >= 1
            and intercept >= 1
        ),
    }

    return {
        "bundle_version": cases.version,
        "bundle_stage": cases.stage,
        "bundle_sha256": cases.bundle_sha256,
        "audit_entries": len(audit_rows),
        "macro_entries": len(evidence_rows),
        "macro_successes": sum(event["failure"] is None for event in refs.values()),
        "macro_failures": sum(event["failure"] is not None for event in refs.values()),
        "last_audit_sha256": audit_rows[-1]["sha256"] if audit_rows else None,
        "last_evidence_sha256": evidence_rows[-1]["sha256"] if evidence_rows else None,
        "dual_progress": dual_progress,
        "runs": totals,
    }
