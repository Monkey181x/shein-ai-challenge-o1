"""Confirm exact versions and load every package, including native libraries."""

import importlib
import sys
from importlib.metadata import version

LOCK = {
    "numpy": ("numpy", "1.26.4"),
    "pandas": ("pandas", "2.2.3"),
    "scipy": ("scipy", "1.13.1"),
    "scikit-learn": ("sklearn", "1.5.2"),
    "lightgbm": ("lightgbm", "4.5.0"),
    "xgboost": ("xgboost", "2.1.4"),
}

if __name__ == "__main__":
    if sys.version_info[:3] != (3, 9, 6):
        raise SystemExit("Expected Python 3.9.6")
    print(f"Python {sys.version.split()[0]}")
    for package, (module, expected) in LOCK.items():
        actual = version(package)
        if actual != expected:
            raise SystemExit(f"{package}: expected {expected}, got {actual}")
        importlib.import_module(module)
        print(f"{package}=={actual} (import passed)")
