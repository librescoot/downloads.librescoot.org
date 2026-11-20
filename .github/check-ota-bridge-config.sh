#!/usr/bin/env bash
set -euo pipefail
stable=${STABLE_BRIDGE_TAG:-}
testing=${TESTING_BRIDGE_TAG:-}
nightly=${NIGHTLY_BRIDGE_TAG:-}
has_zstd=$(jq -r 'any(.[]; any(.assets[]?; .name | endswith(".ota-zstd.json")))')
if [ -n "$stable$testing$nightly" ] && { [ -z "$stable" ] || [ -z "$testing" ]; }; then
  echo 'ERROR: stable and testing bridge tags must both be set' >&2
  exit 1
fi
if [ "$has_zstd" = true ] && { [ -z "$stable" ] || [ -z "$testing" ] || [ -z "$nightly" ]; }; then
  echo 'ERROR: zstd-only release exists but not all legacy bridge pins are configured' >&2
  exit 1
fi
