#!/usr/bin/env python3
"""Stage an explicit production publication.

From weather_routing_pi's ci/prepare-publication-artifacts.py, without the
reuse of an earlier workflow's builds (its --source-receipt): the builds always
come from this workflow's workspace.
"""
import argparse
import importlib.util
from pathlib import Path
import subprocess

spec = importlib.util.spec_from_file_location(
    "publication", Path(__file__).with_name("prepare-alpha-artifacts.py"))
publication = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publication)


def stage(artifacts, output, channel, build_number):
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    repository = publication.profile_for(channel)["source"]
    publication.prepare(artifacts, output, revision, build_number, channel, repository)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifacts", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--channel", choices=publication.PROFILES, required=True)
    parser.add_argument("--build-number", required=True)
    args = parser.parse_args()
    stage(args.artifacts, args.output, args.channel, args.build_number)
