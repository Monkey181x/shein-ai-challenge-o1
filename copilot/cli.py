"""Direct evaluator entry point for blind replay, dual progress and offline checks."""

import argparse
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from copilot.__main__ import main
from copilot.cases import BUNDLES, IDS, REASONS
from copilot.review import DECISIONS, RUNS


def direct(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--replay", action="store_true", help="write blind cases as JSON with dual progress summary")
    mode.add_argument("--status", "--progress", dest="status", action="store_true",
                      help="show live_human_api and question reversal dual progress counters")
    mode.add_argument("--case", choices=IDS, help="inspect or run one offline case review closed loop")
    mode.add_argument("--verify", action="store_true", help="verify local audit and macro evidence ledgers")
    mode.add_argument("--self-check", action="store_true", help="run checks against local fixtures and loopback")
    parser.add_argument("--data-dir", type=Path, help="optional local data root for official row overlay")
    parser.add_argument("--bundle", choices=BUNDLES, help="select replay bundle (default: replay_bundle.json)")
    parser.add_argument("--log-dir", type=Path, help="ledger directory for progress, case or verify")
    parser.add_argument("--priority-only", action="store_true", help="restrict --replay to the 28 priority cases")
    parser.add_argument("--json", action="store_true", help="print pure JSON for --status/--progress")
    parser.add_argument("--stance", choices=sorted(DECISIONS), help="initial stance for --case")
    parser.add_argument("--question", help="follow-up question for --case")
    parser.add_argument("--decision", choices=sorted(DECISIONS), help="final decision for --case")
    parser.add_argument("--reason", choices=REASONS, help="R01-R12 reason code for --case")
    parser.add_argument("--with-macro", action="store_true", help="record macro check during --case")
    parser.add_argument("--question-reversed", action="store_true", help="mark reversal for --case")
    parser.add_argument("--run-kind", choices=sorted(RUNS), default="preflight")
    args = parser.parse_args(argv)

    if args.self_check:
        if args.data_dir is not None or args.bundle is not None or args.log_dir is not None:
            parser.error("--data-dir, --bundle and --log-dir do not apply to --self-check")
        return main(["self-test"])

    if args.status:
        command = ["status"]
        if args.json:
            command.append("--json")
    elif args.verify:
        command = ["verify"]
    elif args.case:
        command = ["case", args.case, "--run-kind", args.run_kind]
        if args.stance:
            command.extend(("--stance", args.stance))
        if args.with_macro:
            command.append("--with-macro")
        if args.question:
            command.extend(("--question", args.question))
        if args.decision:
            command.extend(("--decision", args.decision))
        if args.reason:
            command.extend(("--reason", args.reason))
        if args.question_reversed:
            command.append("--question-reversed")
    else:
        command = ["replay"]
        if args.priority_only:
            command.append("--priority-only")

    if args.data_dir is not None:
        command.extend(("--data-dir", str(args.data_dir)))
    if args.bundle is not None:
        command.extend(("--bundle", args.bundle))
    if args.log_dir is not None:
        command.extend(("--log-dir", str(args.log_dir)))
    return main(command)


if __name__ == "__main__":
    raise SystemExit(direct())
