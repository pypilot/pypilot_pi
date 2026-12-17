#!/usr/bin/env python3
"""Validate and stage qualified packages for an explicit publication channel.

From weather_routing_pi's ci/prepare-alpha-artifacts.py (the name is kept so the
scripts can be compared side by side; it stages the production channel). The
plugin's identity is derived from CMakeLists.txt (ci/plugin_identity.py) and its
build jobs from .circleci/config.yml (ci/circleci_jobs.py), so this file is the
same in every plugin.
"""

import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import tarfile
import xml.etree.ElementTree as ET

from importlib.util import module_from_spec, spec_from_file_location

_identity_spec = spec_from_file_location("plugin_identity", Path(__file__).with_name("plugin_identity.py"))
_identity = module_from_spec(_identity_spec)
_identity_spec.loader.exec_module(_identity)
SETTINGS = _identity.identity()
PACKAGE = SETTINGS["package"]
REPOSITORY = SETTINGS["repository"]
PROFILES = {
    "production": {
        "package": PACKAGE, "name": SETTINGS["name"], "repository": REPOSITORY,
        "source": SETTINGS["source"], "allowed_sources": {SETTINGS["source"]},
    },
}
# Plugin versions: three or four numeric parts (CMakeLists.txt PACKAGE_VERSION).
VERSION = r"\d+(?:\.\d+){2,3}"


def release_build_jobs():
    """The build jobs of the release workflow, from .circleci/config.yml."""
    spec = spec_from_file_location("circleci_jobs", Path(__file__).with_name("circleci_jobs.py"))
    jobs = module_from_spec(spec)
    spec.loader.exec_module(jobs)
    return jobs.build_jobs("release")


def translations_problem(names):
    spec = spec_from_file_location("translations", Path(__file__).with_name("translations.py"))
    translations = module_from_spec(spec)
    spec.loader.exec_module(translations)
    return translations.problem(names)


def value(root, field):
    text = (root.findtext(field) or "").strip()
    if not text:
        raise ValueError(f"Missing metadata field: {field}")
    return text


def profile_for(channel):
    if channel not in PROFILES:
        raise ValueError(f"Unknown publication channel: {channel}")
    return PROFILES[channel]


def inspect_pair(directory, channel="production"):
    profile = profile_for(channel)
    package_name = profile["package"]
    archives = list(directory.glob("*.tar.gz"))
    if len(archives) != 1:
        raise ValueError(f"Expected exactly one archive: {directory}")
    archive = archives[0]
    if not archive.name.startswith(package_name + "-"):
        raise ValueError(f"Wrong archive identity: {archive.name}")
    metadata = archive.with_name(archive.name[:-7] + ".xml")
    if not metadata.is_file():
        match = re.match(rf"{package_name}-({VERSION})-", archive.name)
        candidates = list(directory.glob(f"{package_name}-{match[1]}-*.xml")) if match else []
        if len(candidates) != 1:
            raise ValueError(f"No unique same-version XML: {archive}")
        metadata = candidates[0]
    root = ET.parse(metadata).getroot()
    if root.tag != "plugin" or value(root, "name") != profile["name"]:
        raise ValueError(f"Wrong plugin name: {metadata}")
    if value(root, "source") not in profile["allowed_sources"]:
        raise ValueError(f"Wrong source repository: {metadata}")
    version = value(root, "version")
    if not re.fullmatch(VERSION, version) or not archive.name.startswith(f"{package_name}-{version}-"):
        raise ValueError(f"Archive/XML version mismatch: {archive}")
    target = tuple(value(root, key) for key in ("target", "target-version", "target-arch"))
    if any(not re.fullmatch(r"[\w.+;-]+", item) for item in target):
        raise ValueError(f"Invalid target: {target}")
    libraries = {f"lib{package_name}.so", f"lib{package_name}.dylib", f"{package_name}.dll"}
    with tarfile.open(archive, "r:gz") as package:
        members = package.getmembers()
        if any(PurePosixPath(item.name).is_absolute() or ".." in PurePosixPath(item.name).parts for item in members):
            raise ValueError(f"Unsafe archive path: {archive}")
        if sum(item.isfile() and PurePosixPath(item.name).name in libraries for item in members) != 1:
            raise ValueError(f"Missing/duplicate {profile['name']} library: {archive}")
        if any(re.match(r"(?:lib)?g(?:test|mock)", PurePosixPath(item.name).name) for item in members):
            raise ValueError(f"Test library included: {archive}")
        untranslated = translations_problem(item.name for item in members if item.isfile())
        if untranslated:
            raise ValueError(f"{archive.name}: {untranslated}")
        # The template's builds add metadata.xml at publication, not at build time.
        # If a build already embedded one, it must agree with the external XML.
        embedded_members = [item for item in members if item.name in ("metadata.xml", "./metadata.xml")]
        if len(embedded_members) > 1:
            raise ValueError(f"Duplicate embedded metadata: {archive}")
        if embedded_members:
            embedded_root = ET.fromstring(package.extractfile(embedded_members[0]).read())
            for field in ("name", "version", "api-version", "source", "target", "target-version", "target-arch"):
                if value(embedded_root, field) != value(root, field):
                    raise ValueError(f"Embedded metadata {field} mismatch: {archive}")
            for field in ("build-target", "build-gtk"):
                if (embedded_root.findtext(field) or "").strip() != (root.findtext(field) or "").strip():
                    raise ValueError(f"Embedded metadata {field} mismatch: {archive}")
    return archive, root, version, target, metadata.name


def prepare(artifact_root, output, revision, build_number, channel="production",
            source_repository=None, jobs=None):
    """Stage one package per build job. jobs: the build job names, by default the
    release workflow's build jobs in .circleci/config.yml."""
    profile = profile_for(channel)
    package_name, repository = profile["package"], profile["repository"]
    source_repository = source_repository or profile["source"]
    if source_repository not in profile["allowed_sources"]:
        raise ValueError("Source repository does not match the publication channel")
    if not re.fullmatch(r"[0-9a-f]{7,40}", revision) or not re.fullmatch(r"\d+", build_number):
        raise ValueError("Expected commit SHA and numeric CircleCI build number")
    jobs = set(jobs if jobs is not None else release_build_jobs())
    directories = {path.parent.name: path for path in artifact_root.glob("*/package")}
    if set(directories) != jobs:
        raise ValueError(f"Incomplete/unexpected matrix: missing {sorted(jobs - set(directories))}, "
                         f"unexpected {sorted(set(directories) - jobs)}")
    pairs = [(name, *inspect_pair(directories[name], channel)) for name in sorted(jobs)]
    if len({pair[3] for pair in pairs}) != 1:
        raise ValueError("Mixed versions")
    # Each build job must publish its own catalogue platform.
    if len({pair[4] for pair in pairs}) != len(jobs):
        raise ValueError("Duplicate platform metadata: two build jobs publish the same target")
    # Every file is staged in one directory: names must not collide.
    staged_names = [pair[1].name for pair in pairs] + [pair[5] for pair in pairs]
    if len(set(staged_names)) != len(staged_names):
        raise ValueError("Two platforms produce the same archive or XML file name")
    output.mkdir(parents=True, exist_ok=False)
    embed_spec = spec_from_file_location("embed", Path(__file__).with_name("embed-package-metadata.py"))
    embed_module = module_from_spec(embed_spec)
    embed_spec.loader.exec_module(embed_module)
    uploads = []
    inputs = []
    for matrix_name, archive, root, version, target, metadata_name in pairs:
        cloud_version = f"{version}+{build_number}.{revision[:7]}"
        # Cloudsmith package name: the template's existing one, the build's XML file
        # name without .xml (weather_routing_pi builds it from the target fields).
        base = metadata_name[:-len(".xml")]
        destination = output
        url = f"https://dl.cloudsmith.io/public/{repository}/raw/names/{base}-tarball/versions/{cloud_version}/{archive.name}"
        root.find("tarball-url").text = "\n    " + url + "\n  "
        staged_metadata = destination / metadata_name
        # Bytes, not ElementTree.write(): its text mode writes CRLF on Windows.
        staged_metadata.write_bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))
        staged_archive = destination / archive.name
        embed_module.embed(archive, staged_metadata, staged_archive)
        with tarfile.open(staged_archive, "r:gz") as package:
            embedded = package.extractfile("metadata.xml").read()
        if ET.tostring(ET.fromstring(embedded)) != ET.tostring(ET.parse(staged_metadata).getroot()):
            raise ValueError(f"Embedded metadata differs: {staged_archive}")
        with archive.open("rb") as stream:
            input_digest = hashlib.file_digest(stream, "sha256").hexdigest()
        inputs.append({"job": matrix_name, "file": archive.name, "sha256": input_digest,
                       "target": list(target)})
        for name, file in ((base + "-metadata", staged_metadata), (base + "-tarball", staged_archive)):
            with file.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            uploads.append({"name": name, "version": cloud_version, "catalogue": True,
                            "file": str(file.resolve()), "sha256": digest})
    (output / "uploads.json").write_text(json.dumps(uploads, indent=2) + "\n")
    (output / "publication.json").write_text(json.dumps({
        "channel": channel, "repository": repository, "package": package_name,
        "source_repository": source_repository, "source_revision": revision,
        "inputs": inputs, "uploads": uploads,
    }, indent=2) + "\n")
    print(f"Publication: {profile['name']} -> {repository}; source {revision}")
    print(f"Validated {len(pairs)} importable platform pairs; {len(uploads)} uploads staged")
