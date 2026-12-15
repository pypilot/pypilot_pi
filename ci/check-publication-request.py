#!/usr/bin/env python3
"""Reject mismatched release requests before staging the build matrix.

From weather_routing_pi's ci/check-publication-request.py, without its
xweather-alpha channel. The repository comes from ci/plugin_identity.py.
"""
import argparse
import importlib.util
import os
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "publication", Path(__file__).with_name("prepare-alpha-artifacts.py"))
publication = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publication)


def check(channel, branch, repository):
    profile = publication.profile_for(channel)
    expected = profile["source"].rstrip("/").rsplit("/", 1)[-1]
    if channel == "production" and (branch != "master" or repository != expected):
        raise ValueError(f"Production publication must be triggered from {expected} master")
    print(f"Release request: {channel} -> {profile['repository']}; build and qualify the matrix")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", required=True)
    args = parser.parse_args()
    check(args.channel, os.environ.get("CIRCLE_BRANCH", ""), os.environ.get("CIRCLE_PROJECT_REPONAME", ""))
