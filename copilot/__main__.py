"""Run the local Copilot, replay cases, check dual progress, or verify evidence."""

import argparse
import json
import sys
from pathlib import Path

from .cases import BUNDLES, DEFAULT_BUNDLE, Cases, IDS, REASONS
from .evidence import (
    PUBLIC_EVIDENCE_CHAIN,
    ledgers,
    progress_summary,
    progress_summary_path,
    read_ledger_rows,
    verify_records,
)
from .evaluation import approve_release
from .review import DECISIONS, RUNS, ReviewSession, compare
from .server import Server


ROOT = Path(__file__).resolve().parents[1]


def dump(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def format_dual_progress(progress, log_dir=None):
    live_n = progress["live_human_api_interactions"]
    live_t = progress["live_target"]
    rev_n = progress["question_reversal_closures"]
    rev_t = progress["reversal_target"]
    salvage = progress["salvage_reversals"]
    intercept = progress["intercept_reversals"]
    modes = progress["completed_by_mode"]
    lines = [
        "=== Copilot 双进度计数器 ===",
        f"已达成 live_human_api 交互：{live_n} / {live_t}",
        f"已达成追问推翻闭环：{rev_n} / {rev_t}（正向打捞 驳回→放行：{salvage} ｜ 反向拦截 放行→驳回：{intercept}）",
        f"分模式已完成数：live_human_api={modes['live_human_api']} | offline_replay={modes['offline_replay']} "
        f"| mechanism_replay_40={modes['mechanism_replay_40']} | h2_auto_blind={modes['h2_auto_blind']}",
    ]
    if log_dir is not None:
        lines.append(f"日志目录：{log_dir}")
    return "\n".join(lines)


def _detect_bundle_for_verify(data_dir, audit_rows):
    target_sha = audit_rows[0]["event"]["bundle_sha256"] if audit_rows else None
    if target_sha:
        for candidate in BUNDLES:
            try:
                loaded = Cases(data_dir, candidate, load_history=False)
                if loaded.bundle_sha256 == target_sha:
                    return candidate
            except (OSError, ValueError):
                continue
    return DEFAULT_BUNDLE


def _resolve_read_target(args):
    if args.log_dir is not None:
        return args.log_dir
    preflight = args.data_dir / "copilot" / "m3_preflight"
    if (preflight / "audit.jsonl").exists() or (preflight / "evidence.jsonl").exists():
        return preflight
    if PUBLIC_EVIDENCE_CHAIN.exists():
        return PUBLIC_EVIDENCE_CHAIN
    return preflight


def paths(parser, default_bundle=DEFAULT_BUNDLE):
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--bundle", choices=BUNDLES, default=default_bundle)
    parser.add_argument("--log-dir", type=Path, help="default: DATA_DIR/copilot/m3_preflight")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    server = commands.add_parser("server")
    paths(server)
    server.add_argument("--port", type=int, default=8765)
    server.add_argument("--offline", action="store_true")
    server.add_argument("--run-kind", choices=sorted(RUNS), default="preflight")
    server.add_argument("--freeze-record", type=Path, help="required for formal buyer capture")
    replay = commands.add_parser("replay")
    paths(replay)
    replay.add_argument("--priority-only", action="store_true", help="output only the 28 priority cases")
    one = commands.add_parser("case")
    paths(one)
    one.add_argument("case_id", choices=IDS)
    one.add_argument("--question")
    one.add_argument("--decision", choices=sorted(DECISIONS))
    one.add_argument("--reason", choices=REASONS)
    one.add_argument("--stance", choices=sorted(DECISIONS))
    one.add_argument("--run-kind", choices=sorted(RUNS), default="preflight")
    one.add_argument("--question-reversed", action="store_true")
    one.add_argument("--with-macro", action="store_true")
    for name in ("status", "progress"):
        st = commands.add_parser(name)
        paths(st)
        st.add_argument("--json", action="store_true", help="print JSON only without banner")
    ver = commands.add_parser("verify")
    paths(ver, default_bundle=None)
    commands.add_parser("self-test")
    args = parser.parse_args(argv)
    if args.command == "self-test":
        from .selftest import run
        return run()
    try:
        if args.command in {"verify", "status", "progress", "replay"}:
            read_target = _resolve_read_target(args)
            if args.command == "verify":
                audit_rows, evidence_rows = read_ledger_rows(read_target)
                bundle = args.bundle or _detect_bundle_for_verify(args.data_dir, audit_rows)
                cases = Cases(args.data_dir, bundle)
                dump(verify_records(cases, audit_rows, evidence_rows))
                return 0
            cases = Cases(args.data_dir, args.bundle)
            if args.command == "replay":
                try:
                    progress = progress_summary_path(cases, read_target)
                    print(format_dual_progress(progress, read_target), file=sys.stderr)
                except (OSError, ValueError):
                    pass
                queue_rows = cases.queue(priority_only=args.priority_only)
                dump([dict(**cases.blind(row["case_id"]), comparison=compare(cases.blind(row["case_id"])))
                      for row in queue_rows])
                return 0
            progress = progress_summary_path(cases, read_target)
            payload = {
                "bundle": cases.bundle_name,
                "bundle_version": cases.version,
                "bundle_stage": cases.stage,
                "bundle_sha256": cases.bundle_sha256,
                "log_dir": str(read_target),
                "priority_queue": cases.priority_summary,
                "dual_progress": progress,
            }
            if not args.json:
                print(format_dual_progress(progress, read_target))
                print()
            dump(payload)
            return 0

        log_dir = args.log_dir or (args.data_dir / "copilot" / "m3_preflight")
        audit, evidence = ledgers(log_dir)
        cases = Cases(args.data_dir, args.bundle)
        if args.command == "server":
            if not 0 <= args.port <= 65535:
                parser.error("port out of range")
            if args.run_kind == "buyer":
                if cases.stage != "final" or args.log_dir is None or args.freeze_record is None:
                    parser.error("buyer runs require the frozen bundle, freeze record and an explicit log directory")
                try:
                    approve_release(cases, args.freeze_record)
                except (OSError, ValueError, TypeError, KeyError):
                    parser.error("the freeze record does not match the local release")
            progress = progress_summary(cases, audit, evidence)
            with Server(args.port, cases, audit, evidence, args.run_kind, args.offline) as app:
                print(f"Copilot: {app.origin} [{cases.version}/{cases.stage}/{args.run_kind}]", flush=True)
                print(format_dual_progress(progress, log_dir), flush=True)
                try:
                    app.serve_forever()
                except KeyboardInterrupt:
                    pass
        elif args.command == "case":
            if bool(args.decision) != bool(args.reason):
                parser.error("--decision and --reason must be provided together")
            if not (args.question or args.decision or args.stance or args.with_macro):
                view = cases.blind(args.case_id)
                dump(dict(**view, comparison=compare(view)))
                return 0
            session = ReviewSession(cases, audit, evidence, args.run_kind, offline=True)
            view = session.apply("open", args.case_id, {})
            if args.stance:
                view = session.apply("stance", args.case_id, {"decision": args.stance})
            if args.with_macro:
                view = session.apply("macro", args.case_id, {})
            if args.question:
                view = session.apply("question", args.case_id, {"question": args.question})
            if args.decision:
                view = session.apply("review", args.case_id, {
                    "decision": args.decision,
                    "reason": args.reason,
                    "question_reversed": bool(args.question_reversed),
                })
            dump(view)
    except (OSError, ValueError, TypeError, KeyError):
        print("Copilot 操作失败。请检查私有输入、本地端口及证据链完整性。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
