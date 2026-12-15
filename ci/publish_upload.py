#!/usr/bin/env python3
"""Upload a staged publication to Cloudsmith, all or nothing.

Usage: publish_upload.py <staged-dir> [--dry-run]

Reads <staged-dir>/publication.json (from publish_stage.py) and:
  1. re-checks every file's SHA-256 against the manifest;
  2. checks the API key (cloudsmith whoami) and, for prod, that no package of this
     version is already in the repository (a released version is never replaced);
  3. uploads every file, waiting for Cloudsmith to finish processing each one;
  4. if any upload fails, deletes every package this run created, so a re-run starts clean.

Alpha and beta uploads use --republish (same name+version replaces the old file), as
the template always has. Results: <staged-dir>/published.json or rollback.json.
Needs CLOUDSMITH_API_KEY and cloudsmith-cli. Without the key it stops without error
(forked pull requests get no secrets), like the old per-job upload.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def cloudsmith(*args, check=True):
    result = subprocess.run(["cloudsmith", *args], capture_output=True, text=True)
    if check and result.returncode:
        raise RuntimeError(f"cloudsmith {args[0]} {args[1] if len(args) > 1 else ''} failed: "
                           f"{(result.stderr or result.stdout).strip()[-800:]}")
    return result


def find_packages(repository, name=None, version=None):
    """Packages in the repository matching name and/or version exactly."""
    query = " AND ".join(f"{k}:{v}" for k, v in (("name", name), ("version", version)) if v)
    out = cloudsmith("list", "packages", repository, "-q", query, "-l", "100", "-F", "json").stdout
    data = json.loads(out).get("data", [])
    return [p for p in data
            if (name is None or p.get("name") == name) and (version is None or p.get("version") == version)]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("staged", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="check everything, upload nothing")
    args = parser.parse_args()
    pub = json.loads((args.staged / "publication.json").read_text(encoding="utf-8"))
    repo, channel = pub["repository"], pub["channel"]

    bad = [u["file"] for u in pub["uploads"] if sha256(args.staged / u["file"]) != u["sha256"]]
    if bad:
        print("REFUSED: files changed since staging:", ", ".join(bad))
        return 1
    if not os.environ.get("CLOUDSMITH_API_KEY"):
        print("No CLOUDSMITH_API_KEY: nothing uploaded (forked pull request or no key set)")
        return 0
    cloudsmith("whoami")
    print(f"{pub['package']} {pub['plugin_version']}: {len(pub['uploads'])} files -> {repo} ({channel})")

    if channel == "prod":
        versions = sorted({u["version"] for u in pub["uploads"]})
        existing = [p for v in versions for p in find_packages(repo, version=v)]
        if existing:
            print(f"REFUSED: {repo} already has version {versions}: "
                  + ", ".join(p["name"] for p in existing[:10]))
            print("Bump the version (and tag) before releasing again.")
            return 1
    if args.dry_run:
        print("Dry run: checks passed, nothing uploaded")
        return 0

    created = []
    try:
        for u in pub["uploads"]:
            push = ["push", "raw", repo, str(args.staged / u["file"]), "--name", u["name"],
                    "--version", u["version"], "--summary", u["summary"]]
            if channel != "prod":
                push.append("--republish")
            print(f"  upload {u['file']}")
            cloudsmith(*push)  # waits for Cloudsmith to finish processing (sync)
            matches = find_packages(repo, name=u["name"], version=u["version"])
            if not matches:
                raise RuntimeError(f"{u['name']} {u['version']} not found after upload")
            newest = max(matches, key=lambda p: p.get("uploaded_at") or "")
            created.append({**u, "slug": newest["slug_perm"], "cdn_url": newest.get("cdn_url")})
    except Exception as error:  # roll back everything from this run
        print(f"UPLOAD FAILED: {error}")
        print(f"Rolling back {len(created)} package(s) uploaded by this run")
        left = []
        for c in created:
            if cloudsmith("delete", f"{repo}/{c['slug']}", "-y", check=False).returncode:
                left.append(c)
        (args.staged / "rollback.json").write_text(json.dumps(
            {"error": str(error), "deleted": [c for c in created if c not in left],
             "delete_by_hand": left}, indent=2) + "\n", encoding="utf-8")
        if left:
            print("Could not delete, remove by hand:", ", ".join(f"{c['name']} ({c['slug']})" for c in left))
        return 1
    (args.staged / "published.json").write_text(json.dumps(
        {"repository": repo, "channel": channel, "packages": created}, indent=2) + "\n", encoding="utf-8")
    print(f"Published {len(created)} files to {repo}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
