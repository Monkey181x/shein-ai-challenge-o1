"""Frozen-release gate and local participant/H2 evaluation."""

import csv
import hashlib
import json
import math
import random
import re
from collections import Counter
from pathlib import Path

from .cases import ALLOW_COST, FIT_WINDOWS, IDS, REJECT_COST, TIERS
from .evidence import DIRECTIONS, verify_records
from .ledger import HEX, digest, is_timestamp
from .macro import ENUMS
from .review import MACRO_NUDGE, decision


H2_IDS = tuple(f"H2-{index:03d}" for index in range(1, 201))
PROTOCOL = Path(__file__).resolve().parents[1] / "docs" / "附M" / "H2冻结前评估协议.md"
H2_SEED = 42
BOOTSTRAP_REPLICATES = 4000


def file_sha256(path):
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def approve_release(cases, record_path):
    if cases.stage != "final" or record_path is None or cases.official is None:
        raise ValueError("requires the frozen bundle, official data and release record")
    record = json.loads(record_path.read_bytes())
    files = {
        "protocol_sha256": PROTOCOL,
        "review_sample_sha256": cases.official / "human_review_sample.csv",
        "train_sha256": cases.official / "train.csv",
    }
    keys = {"state", "frozen_at", "model_version", "bundle_sha256", *files}
    if (set(record) != keys or record["state"] != "m2_frozen" or not is_timestamp(record["frozen_at"])
            or record["bundle_sha256"] != cases.bundle_sha256
            or {case["model"]["version"] for case in cases.all.values()} != {record["model_version"]}
            or any(record[key] != file_sha256(path) for key, path in files.items())):
        raise ValueError("freeze record mismatch")
    return record


def participant_plan(seed=42, participants=4):
    if not 1 <= participants <= len(IDS):
        raise ValueError("participant count out of range")
    order = list(IDS)
    random.Random(seed).shuffle(order)
    return {"phase": "planning_only", "seed": seed, "warmup": "synthetic_only",
            "assignments": [{"case_id": case, "participant": f"P{index % participants + 1:02d}",
                             "order": index // participants + 1} for index, case in enumerate(order)]}


def participant_summary(cases, audit, evidence, attestations):
    audit_rows, evidence_rows = audit.records(), evidence.records()
    verify_records(cases, audit_rows, evidence_rows)
    reviews = {}
    states = {}
    macro = {row["sha256"]: row["event"] for row in evidence_rows}
    for row in audit_rows:
        event = row["event"]
        if event["run_kind"] != "buyer":
            continue
        key = event["session"], event["case_id"]
        state = states.setdefault(key, dict(stance=None, questions=0, live=False, attempted=False, usable=False))
        if event["event_type"] == "stance":
            state["stance"] = event["decision"]
        elif event["event_type"] == "macro":
            state["attempted"] = True
            state["usable"] |= macro[event["evidence_sha256"]]["failure"] is None
        elif event["event_type"] == "question":
            state["questions"] += 1
            state["live"] |= event["llm_status"] == "ok"
        elif event["event_type"] == "review":
            reviews[row["sha256"]] = (event, state)
    if not isinstance(attestations, list):
        raise ValueError("invalid participant attestations")
    participants, unique, interactions, live, positive = set(), set(), set(), set(), set()
    changed = Counter(dict.fromkeys(DIRECTIONS, 0))
    for attestation in attestations:
        if (set(attestation) != {"review_sha256", "participant", "observed", "change_cause"}
                or attestation["observed"] is not True
                or not re.fullmatch(r"P[0-9]{2,3}", attestation["participant"])
                or attestation["change_cause"] not in {"question", "other", "none", "unclear"}):
            raise ValueError("invalid human attestation")
        event, state = reviews[attestation["review_sha256"]]
        case = event["case_id"]
        if case in unique:
            raise ValueError("case already attested")
        unique.add(case)
        participants.add(attestation["participant"])
        if not (state["stance"] and state["questions"] and state["attempted"]):
            if attestation["change_cause"] == "question":
                raise ValueError("attested change lacks a complete sequence")
            continue
        interactions.add(case)
        if state["live"]:
            live.add(case)
        if state["usable"]:
            positive.add(case)
        if attestation["change_cause"] == "question":
            if event["decision"] == state["stance"]:
                raise ValueError("attested change has no decision reversal")
            changed[f'{state["stance"]}→{event["decision"]}'] += 1
    return {"attested_participants": len(participants), "attested_blind_cases": len(unique),
            "missing_blind_cases": [case for case in IDS if case not in unique],
            "independent_human_interactions": len(interactions), "with_live_model": len(live),
            "with_successful_public_macro": len(positive), "question_attributed_reversals": sum(changed.values()),
            "reversals_by_direction": dict(changed),
            "thresholds_met": len(unique) == len(IDS) and len(interactions) >= 25
            and sum(changed.values()) >= 7 and all(changed.values())}


def h2_inventory(official):
    with (official / "human_review_sample.csv").open(encoding="utf-8-sig", newline="") as source:
        ids = [row["item_id"].strip() for row in csv.DictReader(source)]
    if len(ids) != len(H2_IDS) or len(set(ids)) != len(ids) or "" in ids:
        raise ValueError("invalid H2 sample inventory")
    return dict(zip(H2_IDS, ids))


def h2_truth(official):
    inventory = h2_inventory(official)
    aliases = {original: alias for alias, original in inventory.items()}
    found = {}
    with (official / "train.csv").open(encoding="utf-8-sig", newline="") as source:
        for record in csv.DictReader(source):
            alias = aliases.get(record["item_id"].strip())
            if alias is None:
                continue
            if alias in found or record["tier"] not in TIERS or record["listing_batch"] not in {
                "B01", "B02", "B03", "B04", "B05",
            }:
                raise ValueError("invalid H2 truth join")
            found[alias] = (record["tier"], record["listing_batch"])
    if set(found) != set(inventory):
        raise ValueError("incomplete H2 truth join")
    return found


def h2_predictions(packet, model_version, evidence):
    if set(packet) != {"schema", "model_version", "rows"} or packet["schema"] != "h2-blind-v1" or (
        packet["model_version"] != model_version or len(packet["rows"]) != len(H2_IDS)
    ):
        raise ValueError("invalid H2 prediction packet")
    rows = {}
    for row in packet["rows"]:
        if set(row) != {"sample_id", "fit_window", "main_cate", "internal_margin", "macro_ref"}:
            raise ValueError("invalid H2 prediction fields")
        alias, a, ref = row["sample_id"], row["internal_margin"], row["macro_ref"]
        if (alias not in H2_IDS or alias in rows or row["fit_window"] not in FIT_WINDOWS
                or row["main_cate"] not in ENUMS["main_cate"] or type(a) not in (int, float)
                or not math.isfinite(a) or not -4.000001 <= a <= 12.000001):
            raise ValueError("invalid H2 blind score")
        if ref is not None and (not HEX.fullmatch(ref) or evidence[ref]["query"]["main_cate"] != row["main_cate"]):
            raise ValueError("invalid H2 macro reference")
        rows[alias] = row
    return rows


def prediction_binding(raw, release_record, rows):
    return {"predictions_sha256": digest(raw), "freeze_record_sha256": digest(release_record),
            "referenced_macro_sha256": sorted({r["macro_ref"] for r in rows.values() if r["macro_ref"] is not None})}


def validate_seal(seal, binding):
    if (set(seal) != {"sealed_at", *binding} or not is_timestamp(seal["sealed_at"])
            or any(seal[key] != value for key, value in binding.items())):
        raise ValueError("H2 seal mismatch")


def h2_result(rows, truth, evidence):
    strata = {name: [] for name in ("all_200", "strict_prior", "b01_same_batch")}
    for alias in H2_IDS:
        row = rows[alias]
        tier, batch = truth[alias]
        same = row["fit_window"] == "held_out_same_batch_replay"
        if same != (batch == "B01"):
            raise ValueError("wrong H2 fit stratum")
        macro = evidence.get(row["macro_ref"])
        nudge = MACRO_NUDGE.get(macro["signal_direction"], 0) if macro else 0
        a, b = decision(row["internal_margin"]), decision(row["internal_margin"] + nudge)
        index = TIERS.index(tier)
        cost = {"放行": ALLOW_COST[index], "驳回": REJECT_COST[index]}
        outcome = (a, b, cost[a], cost[b], macro is not None and macro["failure"] is None)
        strata["all_200"].append(outcome)
        strata["b01_same_batch" if same else "strict_prior"].append(outcome)
    output = {}
    for name, values in strata.items():
        if not values:
            raise ValueError("missing H2 stratum")
        n = len(values)
        paired = [a - b for _, _, a, b, _ in values]
        rnd = random.Random(H2_SEED)
        means = sorted(sum(rnd.choices(paired, k=n)) / n for _ in range(BOOTSTRAP_REPLICATES))
        interval = [means[int((BOOTSTRAP_REPLICATES - 1) * quantile)] for quantile in (0.025, 0.975)]
        output[name] = {
            "n": n, "cost_a_mean": sum(a for _, _, a, _, _ in values) / n,
            "cost_b_mean": sum(b for _, _, _, b, _ in values) / n,
            "paired_cost_reduction_mean": sum(paired) / n, "paired_bootstrap_95": interval,
            "with_macro": sum(present for _, _, _, _, present in values),
            "decision_changes": {d: sum(a + "→" + b == d for a, b, _, _, _ in values) for d in DIRECTIONS},
        }
    primary = output["strict_prior"]
    return {"strata": output, "primary": "strict_prior",
            "supports_h2": primary["paired_cost_reduction_mean"] > 0 and primary["paired_bootstrap_95"][0] > 0}
