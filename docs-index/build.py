#!/usr/bin/env python3
"""Build the local documentation index used by Claude (see docs-index/manifest.toml).

    python3 docs-index/build.py            build only the libs whose version changed
    python3 docs-index/build.py --check    exit 1 and say what is stale; builds nothing
    python3 docs-index/build.py --force [lib ...]   rebuild these libs (all if none given)

A lib is stale when its version in versions.env, or its manifest entry, differs from what
BUILT.lock recorded, or its raw/ directory is missing. Stdlib only; needs git >= 2.25.
"""
import argparse
import hashlib
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import tomllib

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
RAW = HERE / "raw"
LOCK = HERE / "BUILT.lock"
KEEP = {".md", ".mdx", ".txt", ".rst"}


def read_versions():
    out = {}
    for line in (ROOT / "versions.env").read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            out[key.strip()] = value.strip()
    return out


def entry_hash(entry):
    return hashlib.sha256(json.dumps(entry, sort_keys=True).encode()).hexdigest()[:12]


def git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, check=True, text=True,
                          capture_output=True).stdout.strip()


def build(name, entry, version):
    dest = RAW / f"{name}@{version}"
    with tempfile.TemporaryDirectory(prefix="docs-index-") as tmp:
        clone = ["clone", "--quiet", "--depth", "1", "--filter=blob:none", "--sparse"]
        if entry["ref"] != "HEAD":
            clone += ["--branch", entry["ref"].format(version=version)]
        git(*clone, entry["repo"], tmp)
        git("sparse-checkout", "set", *entry["paths"], cwd=tmp)
        sha = git("rev-parse", "HEAD", cwd=tmp)
        date = git("log", "-1", "--format=%cs", cwd=tmp)

        for old in RAW.glob(f"{name}@*"):
            shutil.rmtree(old)
        files = size = 0
        for rel in entry["paths"]:
            src = pathlib.Path(tmp) / rel
            if not src.is_dir():
                raise SystemExit(f"{name}: không có thư mục '{rel}' trong {entry['repo']} "
                                 f"(repo đổi cấu trúc?) — sửa manifest.toml")
            for f in src.rglob("*"):
                if f.is_file() and f.suffix.lower() in KEEP:
                    out = dest / f.relative_to(tmp)
                    out.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(f, out)
                    files += 1
                    size += f.stat().st_size
    if not files:
        raise SystemExit(f"{name}: không lấy được file docs nào")
    print(f"  {name}@{version}: {files} file, {size / 1e6:.1f} MB, commit {sha[:10]} ({date})")
    return {"version": version, "commit": sha, "commit_date": date,
            "manifest": entry_hash(entry), "files": files}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--force", nargs="*", metavar="LIB")
    args = ap.parse_args()

    libs = tomllib.loads((HERE / "manifest.toml").read_text())["libs"]
    versions = read_versions()
    lock = json.loads(LOCK.read_text()) if LOCK.exists() else {}

    stale = {}
    for name, entry in libs.items():
        version = versions.get(entry["version_var"])
        if version is None:
            raise SystemExit(f"{name}: thiếu {entry['version_var']} trong versions.env")
        built = lock.get(name)
        if args.force is not None and (not args.force or name in args.force):
            stale[name] = "ép build lại"
        elif built is None:
            stale[name] = "chưa build"
        elif built["version"] != version:
            stale[name] = f"{built['version']} -> {version}"
        elif built["manifest"] != entry_hash(entry):
            stale[name] = "manifest.toml đã đổi"
        elif not (RAW / f"{name}@{version}").is_dir():
            stale[name] = "thiếu raw/ (máy mới clone?)"

    if not stale:
        print(f"docs-index: {len(libs)} lib đều khớp versions.env")
        return 0
    if args.check:
        print("docs-index CŨ, chạy `python3 docs-index/build.py`:")
        for name, why in stale.items():
            print(f"  {name}: {why}")
        return 1

    print(f"docs-index: build {len(stale)}/{len(libs)} lib")
    failed = []
    for name, why in stale.items():
        try:
            lock[name] = build(name, libs[name], versions[libs[name]["version_var"]])
        except subprocess.CalledProcessError as e:
            failed.append(name)
            print(f"  {name}: LỖI git: {(e.stderr or '').strip().splitlines()[-1:]}", file=sys.stderr)
        # Ghi sau mỗi lib: lỗi giữa chừng không mất phần đã xong.
        lock = {k: lock[k] for k in libs if k in lock}
        LOCK.write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
