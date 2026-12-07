#!/usr/bin/env python3
"""Offline O1 submission entry point."""

import argparse
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True

from src.o1.config import enforce_single_thread

enforce_single_thread()

from src.o1.io_utils import write_submission
from src.o1.pipeline import predict_data_dir


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    data_dir, output = args.data_dir.resolve(), args.out.resolve()
    entry = Path(__file__).resolve()
    if output.is_relative_to(data_dir) or output == entry or output.is_relative_to(entry.parent / "src"):
        parser.error("--out must not overwrite the input or submission code")
    outcomes = predict_data_dir(data_dir)
    write_submission(output, outcomes)


if __name__ == "__main__":
    main()
