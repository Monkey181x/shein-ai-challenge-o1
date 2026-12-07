"""Stage official downloads, verify the in-archive manifest, then install read-only."""

import hashlib
import json
from pathlib import Path, PurePosixPath
import stat
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import quote
from zipfile import ZipFile

ARCHIVE = "https://imupd-public.sheincorp.cn/d/external-contents/O1.zip"
TEMPLATE_BASE = (
    "https://assets.dotfashion.cn/webassets/recruitment-global-front/44317/39189/"
    "aiChallenge/downloads/"
)
TEMPLATES = ("作品说明单模板.md", "AI协作记录模板.md")
REQUIRED = {
    "README.md", "train.csv", "test_public.csv", "evaluate.py",
    "make_local_datadir.py", "validate_submission.py", "human_review_sample.csv",
}
MAX_ARCHIVE_BYTES = 100 * 1024 * 1024


def sha256(content):
    return hashlib.sha256(content).hexdigest()


def download(url, destination):
    subprocess.run(
        ["curl", "--fail", "--show-error", "--silent", "--location",
         "--proto", "=https", "--proto-redir", "=https", "--max-time", "180",
         "--output", str(destination), url],
        check=True,
    )


def read_archive(path, extracted, verify_only):
    with ZipFile(path) as archive:
        members = {}
        roots = set()
        for member in archive.infolist():
            parts = member.filename.rstrip("/").split("/")
            allowed_mode = (0, stat.S_IFDIR) if member.is_dir() else (0, stat.S_IFREG)
            if (
                "\\" in member.filename or any(p in {"", ".", ".."} for p in parts)
                or len(parts) != (1 if member.is_dir() else 2)
                or stat.S_IFMT(member.external_attr >> 16) not in allowed_mode
            ):
                raise ValueError("Unsafe or unexpected ZIP path/type")
            roots.add(parts[0])
            if member.is_dir():
                continue
            name = parts[1]
            if name in members:
                raise ValueError("Duplicate ZIP entry")
            members[name] = member
        if len(roots) != 1 or sum(m.file_size for m in members.values()) > MAX_ARCHIVE_BYTES:
            raise ValueError("Unexpected ZIP layout or size")
        manifest_bytes = archive.read(members["MANIFEST.json"])
        manifest = json.loads(manifest_bytes)
        if set(manifest) != set(members) - {"MANIFEST.json"} or not REQUIRED <= set(manifest):
            raise ValueError("ZIP entries and MANIFEST do not match")
        results = {"MANIFEST.json": sha256(manifest_bytes)}
        if not verify_only:
            extracted.mkdir()
        for name in sorted(members):
            content = archive.read(members[name])
            digest = sha256(content)
            if name in manifest and manifest[name] != {"bytes": len(content), "sha256": digest}:
                raise ValueError(f"MANIFEST verification failed for {name}")
            results[name] = digest
            if verify_only:
                local = extracted / name
                if local.is_symlink() or sha256(local.read_bytes()) != digest:
                    raise ValueError(f"Extracted copy differs for {name}")
            else:
                (extracted / PurePosixPath(name)).write_bytes(content)
    return results


def assert_readonly(path):
    for item in [path, *path.rglob("*")]:
        if item.is_symlink() or item.stat().st_mode & 0o222:
            raise ValueError(f"Expected immutable permissions for {item.name}")


def evidence(raw, verify_only):
    results = {
        "archive_sha256": sha256((raw / "O1.zip").read_bytes()),
        "manifest_verified": read_archive(raw / "O1.zip", raw / "official", verify_only),
        "template_sha256": {name: sha256((raw / name).read_bytes()) for name in TEMPLATES},
    }
    return results


def main():
    data = Path("data")
    data.mkdir(exist_ok=True)
    raw = data / "raw"
    if raw.exists():
        assert_readonly(raw)
        print(json.dumps(evidence(raw, verify_only=True), ensure_ascii=False, indent=2))
        return
    with TemporaryDirectory(prefix=".official-", dir=data) as tmp:
        stage = Path(tmp)
        ready = stage / "raw"
        ready.mkdir()
        download(ARCHIVE, ready / "O1.zip")
        for name in TEMPLATES:
            download(TEMPLATE_BASE + quote(name), ready / name)
        results = evidence(ready, verify_only=False)
        for item in sorted(ready.rglob("*"), reverse=True):
            item.chmod(0o555 if item.is_dir() else 0o444)
        ready.rename(raw)
        raw.chmod(0o555)
    assert_readonly(raw)
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
