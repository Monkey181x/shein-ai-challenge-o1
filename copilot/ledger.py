"""Append-only local JSON lines with integrity and sequence checks."""

import hashlib
import fcntl
import json
import os
import re
import threading
from datetime import datetime, timezone


HEX = re.compile(r"[0-9a-f]{64}\Z")
ZERO = "0" * 64


def utcnow():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def is_timestamp(value):
    return isinstance(value, str) and datetime.fromisoformat(value).utcoffset() is not None


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def verify_row_sequence(rows, validator):
    records = []
    previous = ZERO
    for number, raw_row in enumerate(rows, 1):
        try:
            if not isinstance(raw_row, dict) or set(raw_row) != {"seq", "prev_sha256", "event", "sha256"}:
                raise ValueError
            row = dict(raw_row)
            checksum = row.pop("sha256")
            if (checksum != digest(canonical(row)) or row["seq"] != number
                    or row["prev_sha256"] != previous):
                raise ValueError
            validator(row["event"])
        except (TypeError, KeyError, ValueError, OverflowError):
            raise ValueError(f"invalid ledger line {number}") from None
        row["sha256"] = checksum
        records.append(row)
        previous = checksum
    return records


class Ledger:
    def __init__(self, path, validator):
        self.path = path
        self.validator = validator
        self.lock = threading.Lock()

    def _records(self, stream):
        parsed = []
        stream.seek(0)
        for number, line in enumerate(stream, 1):
            try:
                if not line.endswith(b"\n"):
                    raise ValueError
                parsed.append(json.loads(line))
            except (TypeError, KeyError, ValueError, OverflowError):
                raise ValueError(f"invalid ledger line {number}") from None
        return verify_row_sequence(parsed, self.validator)

    def records(self):
        with self.lock:
            try:
                with self.path.open("rb") as stream:
                    fcntl.flock(stream, fcntl.LOCK_SH)
                    return self._records(stream)
            except FileNotFoundError:
                return []

    def append(self, event):
        self.validator(event)
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self.path, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600)
            with os.fdopen(fd, "a+b") as stream:
                fcntl.flock(stream, fcntl.LOCK_EX)
                rows = self._records(stream)
                row = {"seq": len(rows) + 1, "prev_sha256": rows[-1]["sha256"] if rows else ZERO,
                       "event": event}
                row["sha256"] = digest(canonical(row))
                stream.write(canonical(row) + b"\n")
                stream.flush()
                os.fsync(stream.fileno())
            return row["sha256"]
