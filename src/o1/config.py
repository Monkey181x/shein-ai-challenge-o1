"""Reproducibility settings and the official utility table."""

import os

MODEL_VERSION = "m2-light-pair-p85-v1"
FINAL_CANDIDATE = "light-pair-p85"
SEED = 42
TIERS = ("S", "A", "B", "C", "D")
GAIN = (15, 7, 3, 1, 0)
COST_ALLOW = (0, 0, 2, 3, 4)
COST_REJECT = (12, 8, 2, 0, 0)
THREAD_VARIABLES = (
    "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS",
)


def enforce_single_thread():
    for variable in THREAD_VARIABLES:
        os.environ[variable] = "1"
