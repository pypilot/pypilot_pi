#!/usr/bin/env python3
"""Check every platform's prepared XML + tarball together and stage them for upload.

Usage: publish_stage.py <workspace-publish-dir> <staged-dir> [--workflow build_all]
                        [--xsd ci/ocpn-plugins.xsd]

Each build job leaves <workspace>/<job>/ with job.json (written by cloudsmith-upload.sh in
stage mode), the metadata XML, the tarball and, for some targets, an installer package.
This script refuses the whole release if anything is missing or inconsistent:

  * a build job of the workflow in .circleci/config.yml left nothing (or something unexpected is there)
  * jobs disagree on plugin, plugin version, Cloudsmith repository or commit
  * prod: jobs disagree on the Cloudsmith version (alpha/beta: one per pipeline)
  * an XML is not well formed, misses a catalogue field, or fails the pinned XSD
    (when xmllint is installed)
  * the XML <version> is not the plugin version, or its tarball-url is not the
    Cloudsmith download URL for this repository, name, version and file
  * the metadata.xml embedded in the tarball differs from the external XML
  * the tarball lacks a translation the plugin has in po/ (translations.py)
  * two jobs produce the same catalogue target (target, target-version, arch)

On success <staged-dir> holds the files and publication.json (channel, repository,
version, every upload with its SHA-256). Nothing is uploaded here.
"""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tarfile
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import translations  # noqa: E402

CATALOGUE_FIELDS = ("name", "version", "release", "summary", "api-version", "open-source",
                    "author", "source", "description", "target", "target-version",
                    "target-arch", "tarball-url", "info-url")
CONSISTENT = ("package", "plugin_version", "repository", "commit")


def text(root, tag):
    node = root.find(tag)
    return (node.text or "").strip() if node is not None else None


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def channel_of(repository):
    suffix = repository.rsplit("-", 1)[-1].lower()
    return suffix if suffix in ("alpha", "beta", "prod") else "unknown"


def embedded_metadata(tarball):
    with tarfile.open(tarball, "r:gz") as tar:
        names = [m for m in tar.getmembers() if Path(m.name).name == "metadata.xml" and m.isfile()]
        if len(names) != 1:
            raise ValueError(f"{tarball.name}: expected one metadata.xml inside, found {len(names)}")
        return tar.extractfile(names[0]).read()


def normalise(xml_bytes):
    return re.sub(rb"\s+", b" ", xml_bytes.replace(b"\r\n", b"\n")).strip()


def check_job(job_dir, problems, xsd):
    try:
        job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        problems.append(f"{job_dir.name}: no readable job.json ({error})")
        return None
    xml_path, tar_path = job_dir / job["metadata_file"], job_dir / job["tarball_file"]
    for path in (xml_path, tar_path):
        if not path.is_file():
            problems.append(f"{job_dir.name}: missing {path.name}")
            return None
    raw = xml_path.read_bytes()
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as error:
        problems.append(f"{job_dir.name}: {xml_path.name} is not well formed ({error})")
        return None
    fields = {tag: text(root, tag) for tag in CATALOGUE_FIELDS}
    for tag, value in fields.items():
        if not value and tag not in ("release",):
            problems.append(f"{job_dir.name}: <{tag}> missing or empty")
    if re.search(r"--(pkg_repo|name|version|filename)--", raw.decode("utf-8", "replace")):
        problems.append(f"{job_dir.name}: unsubstituted --placeholders-- left in the XML")
    if fields["version"] != job["plugin_version"]:
        problems.append(f"{job_dir.name}: XML version {fields['version']} != plugin version {job['plugin_version']}")
    expected_url = (f"https://dl.cloudsmith.io/public/{job['repository']}/raw/names/"
                    f"{job['tarball_name']}/versions/{job['version']}/{job['tarball_file']}")
    if fields["tarball-url"] != expected_url:
        problems.append(f"{job_dir.name}: tarball-url {fields['tarball-url']!r} != {expected_url!r}")
    try:
        if normalise(embedded_metadata(tar_path)) != normalise(raw):
            problems.append(f"{job_dir.name}: metadata.xml inside the tarball differs from {xml_path.name}")
        with tarfile.open(tar_path, "r:gz") as tar:
            untranslated = translations.problem(m.name for m in tar.getmembers() if m.isfile())
        if untranslated:
            problems.append(f"{job_dir.name}: {untranslated}")
    except (OSError, tarfile.TarError, ValueError) as error:
        problems.append(f"{job_dir.name}: cannot read tarball ({error})")
    if xsd and shutil.which("xmllint"):
        result = subprocess.run(["xmllint", "--noout", "--schema", str(xsd), str(xml_path)],
                                capture_output=True, text=True)
        if result.returncode:
            problems.append(f"{job_dir.name}: XSD: {result.stderr.strip()}")
    job["xml"] = fields
    return job


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("staged", type=Path)
    here = Path(__file__).resolve().parent
    parser.add_argument("--workflow", default="build_all",
                        help="workflow in .circleci/config.yml whose build jobs must each leave one package")
    parser.add_argument("--xsd", type=Path, default=here / "ocpn-plugins.xsd")
    args = parser.parse_args()

    sys.path.insert(0, str(here))
    import circleci_jobs
    expected = sorted(circleci_jobs.build_jobs(args.workflow))
    found = sorted(p.name for p in args.workspace.iterdir() if p.is_dir()) if args.workspace.is_dir() else []
    problems = []
    for name in sorted(set(expected) - set(found)):
        problems.append(f"{name}: build job left nothing to publish")
    for name in sorted(set(found) - set(expected)):
        problems.append(f"{name}: not a build job of {args.workflow} in .circleci/config.yml")
    if not shutil.which("xmllint"):
        print("note: xmllint not installed, XSD check skipped")

    jobs = [j for j in (check_job(args.workspace / n, problems, args.xsd)
                        for n in sorted(set(expected) & set(found))) if j]
    for key in CONSISTENT:
        values = {j[key] for j in jobs}
        if len(values) > 1:
            problems.append(f"jobs disagree on {key}: {sorted(values)}")
    channel = channel_of(jobs[0]["repository"]) if jobs else "unknown"
    if channel == "unknown" and jobs:
        problems.append(f"repository {jobs[0]['repository']} does not end in -alpha, -beta or -prod")
    if channel == "prod" and len({j["version"] for j in jobs}) > 1:
        problems.append(f"prod release with several versions: {sorted({j['version'] for j in jobs})}")
    seen = {}
    for j in jobs:
        key = (j["xml"]["target"], j["xml"]["target-version"], j["xml"]["target-arch"])
        if key in seen:
            problems.append(f"{j['job']} and {seen[key]} both publish catalogue target {key}")
        seen[key] = j["job"]

    if problems:
        print("REFUSED: nothing staged")
        for p in problems:
            print("  -", p)
        return 1

    args.staged.mkdir(parents=True, exist_ok=False)
    uploads = []
    for j in jobs:
        dest = args.staged / j["job"]
        dest.mkdir()
        items = [("metadata", j["metadata_file"], j["metadata_name"], j["metadata_summary"]),
                 ("tarball", j["tarball_file"], j["tarball_name"], j["tarball_summary"])]
        if j.get("package_file"):
            items.append(("package", j["package_file"], j["package_name"], j["package_summary"]))
        for kind, filename, name, summary in items:
            shutil.copy2(args.workspace / j["job"] / filename, dest / filename)
            uploads.append({"job": j["job"], "kind": kind, "file": f"{j['job']}/{filename}",
                            "name": name, "version": j["version"], "summary": summary,
                            "sha256": sha256(dest / filename)})
    publication = {
        "package": jobs[0]["package"], "plugin_name": jobs[0]["xml"]["name"],
        "plugin_version": jobs[0]["plugin_version"], "release": jobs[0]["xml"]["release"],
        "channel": channel, "repository": jobs[0]["repository"], "commit": jobs[0]["commit"],
        "branch": jobs[0]["branch"], "tag": jobs[0]["tag"],
        "catalogue": [{"job": j["job"], "file": f"{j['job']}/{j['metadata_file']}",
                       "target": j["xml"]["target"], "target_version": j["xml"]["target-version"],
                       "target_arch": j["xml"]["target-arch"], "tarball_url": j["xml"]["tarball-url"]}
                      for j in jobs],
        "uploads": uploads,
    }
    (args.staged / "publication.json").write_text(json.dumps(publication, indent=2) + "\n", encoding="utf-8")
    print(f"Staged {len(jobs)} platforms, {len(uploads)} files: {publication['package']} "
          f"{publication['plugin_version']} -> {publication['repository']} ({channel})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
