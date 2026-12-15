#!/usr/bin/env bash
# Complete the reviewable publication before the approval hold.
# From weather_routing_pi's ci/stage-reviewed-artifacts.sh. The builds come from
# this workflow's workspace (artifacts/<job>/package), not from a recovered
# earlier workflow.
set -euo pipefail

python3 -m unittest discover -s ci/tests -v
python3 ci/prepare-publication-artifacts.py artifacts reviewed-publication \
  --channel "${PUBLICATION_CHANNEL:?}" --build-number "${CIRCLE_BUILD_NUM:?}"
python3 ci/validate-catalogue-packages.py reviewed-publication
python3 ci/deploy-reviewed-artifacts.py reviewed-publication \
  --channel "$PUBLICATION_CHANNEL" --dry-run
