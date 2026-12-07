"""Create a source-only deterministic O1 package and verify its inventory."""

import argparse
from hashlib import sha256
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from audit_submission import audit
from eval_suite import ROOT


def package_sources(archive, sources, root):
    expected = {path.relative_to(root).as_posix(): path for path in sources}
    if set(archive.namelist()) != set(expected) or len(archive.namelist()) != len(expected):
        raise ValueError("Submission archive inventory differs from audited source")
    for name, source in sorted(expected.items()):
        path = PurePosixPath(name)
        if name != "predict.py" and path.parts[:2] != ("src", "o1"):
            raise ValueError("Submission archive contains files outside predict.py and src/o1")
        if archive.read(name) != source.read_bytes():
            raise ValueError(f"Submission archive source differs: {name}")
    return sorted(expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist/team_pkg.zip")
    parser.add_argument("--source-root", type=Path, default=ROOT)
    args = parser.parse_args()
    dest = args.out.resolve()
    source = args.source_root.resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    sources = audit(source)
    with ZipFile(dest, "x", compression=ZIP_DEFLATED) as zip_file:
        for path in sources:
            entry = ZipInfo(path.relative_to(source).as_posix(), (2026, 1, 1, 0, 0, 0))
            entry.external_attr = 0o100444 << 16
            entry.compress_type = ZIP_DEFLATED
            zip_file.writestr(entry, path.read_bytes())
    with ZipFile(dest) as zip_file:
        names = package_sources(zip_file, sources, source)
    for item in names:
        print(item)
    print(f"path={dest} sha256={sha256(dest.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
