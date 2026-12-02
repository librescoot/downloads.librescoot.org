#!/usr/bin/env bash
set -euo pipefail

# Generate per-channel release index JSON files from GitHub Releases API.
# Output: releases/{channel}.json with the most recent 30 releases per channel,
# containing only the fields the update service needs.

REPO="librescoot/librescoot"
RELEASES_PER_CHANNEL=30
# The stage-0 image the installer writes before it installs an artifact. Pinned
# on purpose and bumped by hand: it carries whatever the installer needs in
# order to run (redis, bluetooth-service, mender-update, zstd), and the firmware
# line a user picks may predate any of that. Artifacts depend on device_type alone,
# so any stage-0 for this board can carry any target version.
BOOTSTRAP_TAG="${BOOTSTRAP_TAG:-v1.3.0}"
API_URL="https://api.github.com/repos/${REPO}/releases"
OUTDIR="${DEST:-src/releases}"

mkdir -p "$OUTDIR"

# A transient network or TLS blip used to abort the whole script through
# pipefail, leaving releases/*.json describing the previous build. Nothing
# downstream notices: vehicles keep reading a stale manifest and simply never
# see the new release. Retry before giving up.
gh_api() {
  curl -sfL --retry 5 --retry-delay 3 --retry-all-errors \
    --connect-timeout 15 --max-time 120 \
    -H "Accept: application/vnd.github+json" \
    -H "User-Agent: librescoot-downloads-gen" \
    ${GITHUB_TOKEN:+-H "Authorization: Bearer ${GITHUB_TOKEN}"} \
    "$@"
}


# Fetch every release: stable has fewer entries than RELEASES_PER_CHANNEL, so
# any fixed page cap eventually pushes old stable releases out of its index.
all_releases="[]"
page=1
while :; do
  page_data=$(gh_api "${API_URL}?per_page=100&page=${page}")
  all_releases=$(echo "$all_releases" "$page_data" | jq -s '.[0] + .[1]')
  [ "$(echo "$page_data" | jq 'length')" -eq 100 ] || break
  page=$((page + 1))
done

total=$(echo "$all_releases" | jq 'length')
echo "Fetched ${total} releases total"

# Filter before building any firmware index, including bootstrap and latest.
all_releases=$(printf '%s\n' "$all_releases" | jq -f "$(dirname "${BASH_SOURCE[0]}")/filter-firmware-releases.jq")

map_releases=$(mktemp -d)
trap 'rm -rf "$map_releases"' EXIT

# Fetch the stable installer separately from its prereleases.
installer_data=$(gh_api \
  "https://api.github.com/repos/librescoot/installer/releases/latest")

if [ -n "$installer_data" ]; then
  echo "$installer_data" \
    | jq -f "$(dirname "${BASH_SOURCE[0]}")/installer-index.jq" \
    > "${OUTDIR}/installer.json"
  echo "installer: $(echo "$installer_data" | jq '.tag_name')"
else
  echo '{"tag_name":"","published_at":null,"release_url":null,"release_notes":"","assets":[]}' \
    > "${OUTDIR}/installer.json"
  echo "installer: failed to fetch"
fi

installer_releases='[]'
page=1
while :; do
  page_data=$(gh_api "https://api.github.com/repos/librescoot/installer/releases?per_page=100&page=$page")
  installer_releases=$(printf '%s\n%s\n' "$installer_releases" "$page_data" | jq -s '.[0] + .[1]')
  [ "$(echo "$page_data" | jq 'length')" -eq 100 ] || break
  page=$((page + 1))
done
printf '%s\n' "$installer_releases" > "$map_releases/installer.json"
python3 "$(dirname "${BASH_SOURCE[0]}")/build-installer-beta-index.py" \
  "$OUTDIR/installer.json" "$map_releases/installer.json" "$OUTDIR/installer-beta.json"
echo "installer beta: $(jq -r '.tag_name // "none newer than stable"' "$OUTDIR/installer-beta.json")"

# Build the per-region index from all retained tile releases. Partial builds
# contain only their selected regions; unchanged regions keep their older URLs.
for repo in osm-tiles valhalla-tiles; do
  echo '[]' > "$map_releases/$repo.json"
  page=1
  while :; do
    page_data=$(gh_api "https://api.github.com/repos/librescoot/${repo}/releases?per_page=100&page=$page")
    printf '%s\n%s\n' "$(<"$map_releases/$repo.json")" "$page_data" \
      | jq -s '.[0] + .[1]' > "$map_releases/next.json"
    mv "$map_releases/next.json" "$map_releases/$repo.json"
    [ "$(echo "$page_data" | jq 'length')" -eq 100 ] || break
    page=$((page + 1))
  done
done
python3 "$(dirname "${BASH_SOURCE[0]}")/build-map-index.py" \
  "$(dirname "${BASH_SOURCE[0]}")/../src/_data/map-regions.json" \
  "$map_releases/osm-tiles.json" "$map_releases/valhalla-tiles.json" "$OUTDIR"

# Generate combined tiles.json keyed by region slug for update checks.
# The jq program lives in tiles-index.jq so .github/test-tiles-index.sh can
# exercise it against fixtures without hitting the GitHub API.
jq -n \
  --slurpfile osm "${OUTDIR}/osm-tiles.json" \
  --slurpfile valhalla "${OUTDIR}/valhalla-tiles.json" \
  -f "$(dirname "${BASH_SOURCE[0]}")/tiles-index.jq" \
  > "${OUTDIR}/tiles.json"
echo "tiles.json: combined index written"

# Activate both map feeds together only when both reviewed inputs are present.
map_attestations="$(dirname "${BASH_SOURCE[0]}")/map-v2-attestations.json"
map_boundary="$(dirname "${BASH_SOURCE[0]}")/map-legacy-boundary.json"
if [ -f "$map_attestations" ] || [ -f "$map_boundary" ]; then
  [ -f "$map_attestations" ] && [ -f "$map_boundary" ] || {
    echo "ERROR: map v2 requires both asset attestations and the legacy boundary" >&2
    exit 1
  }
  map_producers="$(dirname "${BASH_SOURCE[0]}")/map-trusted-producers.json"
  [ -f "$map_producers" ] || { echo "ERROR: missing trusted map producers" >&2; exit 1; }
  echo '{}' > "$map_releases/tag-commits.json"
  while IFS=$'\t' read -r repo tag; do
    [[ "$repo" == osm-tiles || "$repo" == valhalla-tiles ]] || exit 1
    [[ "$tag" =~ ^tiles-[A-Za-z0-9]+$ ]] || exit 1
    ref=$(gh_api "https://api.github.com/repos/librescoot/$repo/git/ref/tags/$tag") || continue
    sha=$(printf '%s' "$ref" | jq -r 'if .object.type == "commit" then .object.sha else empty end')
    [[ "$sha" =~ ^[0-9a-f]{40}$ ]] || continue
    jq --arg repo "$repo" --arg tag "$tag" --arg sha "$sha" '.[$repo][$tag] = $sha' \
      "$map_releases/tag-commits.json" > "$map_releases/next.json"
    mv "$map_releases/next.json" "$map_releases/tag-commits.json"
  done < <(jq -r '.regions[] | ["osm-tiles", .map.version], ["valhalla-tiles", .routing.version] | @tsv' \
    "$OUTDIR/maps-routing.json" | sort -u)
  python3 "$(dirname "${BASH_SOURCE[0]}")/derive-map-attestations.py" \
    "$OUTDIR/maps-routing.json" "$map_attestations" "$map_producers" "$map_releases/tag-commits.json" \
    "$map_releases/map-attestations.json"
  python3 "$(dirname "${BASH_SOURCE[0]}")/prepare-map-feeds.py" \
    "$OUTDIR/maps-routing.json" "$map_releases/map-attestations.json" "$map_boundary" "$map_releases/prepared"
  mkdir -p "$OUTDIR/v2"
  for name in maps-routing.json tiles.json osm-tiles.json valhalla-tiles.json; do
    mv "$map_releases/prepared/$name" "$OUTDIR/$name"
  done
  mv "$map_releases/prepared/v2/maps-routing.json" "$OUTDIR/v2/maps-routing.json"
  echo "map v2 and pinned legacy boundary prepared"
fi

# Generate firmware index for each channel
for channel in nightly testing stable; do
  case "$channel" in
    stable)  prefix="v" ;;
    *)       prefix="${channel}-" ;;
  esac

  echo "$all_releases" | jq --arg prefix "$prefix" --argjson limit "$RELEASES_PER_CHANNEL" '
    [.[] | select(.tag_name | startswith($prefix))
         | select($prefix != "v" or (.prerelease | not))]
    | sort_by(.published_at) | reverse
    | .[:$limit]
    | [.[] | {
        tag_name,
        published_at,
        prerelease,
        assets: [.assets[] | {
          name,
          size,
          sha256: (.digest | if . then ltrimstr("sha256:") else null end),
          url: .browser_download_url
        }]
      }]
  ' > "${OUTDIR}/${channel}.json"

  count=$(jq 'length' "${OUTDIR}/${channel}.json")
  echo "${channel}: ${count} releases"
done

# The pinned stage-0 release, as its own entry. Fetched by tag so its age
# relative to the newest releases does not matter.
if ! bootstrap_release=$(gh_api "${API_URL}/tags/${BOOTSTRAP_TAG}"); then
  bootstrap_release="{}"
fi
echo "[$bootstrap_release]" \
  | jq -f "$(dirname "${BASH_SOURCE[0]}")/filter-firmware-releases.jq" \
  | jq --arg tag "$BOOTSTRAP_TAG" '
  [.[] | select(.tag_name == $tag)]
  | [.[] | {
      tag_name,
      published_at,
      prerelease,
      assets: [.assets[] | {
        name,
        size,
        sha256: (.digest | if . then ltrimstr("sha256:") else null end),
        url: .browser_download_url
      }]
    }]
' > "${OUTDIR}/bootstrap.json"

if [ "$(jq 'length' "${OUTDIR}/bootstrap.json")" -eq 0 ]; then
  # A pin that no longer resolves is worse than no pin: the installer would
  # fall back to the target release's stage-0, which is the behaviour this
  # exists to avoid. Fail loudly so the tag gets bumped.
  echo "ERROR: bootstrap tag ${BOOTSTRAP_TAG} matched no release" >&2
  exit 1
fi
echo "bootstrap: pinned to ${BOOTSTRAP_TAG}"

# Combined latest-per-channel manifest. One fetch gets the current pointer
# for every firmware channel; consumers (installer) avoid three round trips.
# bootstrap is the stage-0 to write first, whichever channel is chosen.
jq -n \
  --slurpfile stable "${OUTDIR}/stable.json" \
  --slurpfile testing "${OUTDIR}/testing.json" \
  --slurpfile nightly "${OUTDIR}/nightly.json" \
  --slurpfile bootstrap "${OUTDIR}/bootstrap.json" '
  {
    stable:  ($stable[0][0]  // null),
    testing: ($testing[0][0] // null),
    nightly: ($nightly[0][0] // null),
    bootstrap: ($bootstrap[0][0] // null)
  }
' > "${OUTDIR}/latest.json"
echo "latest.json: combined latest-per-channel manifest written"

# Verify bridge configuration before publishing any firmware indexes.
STABLE_BRIDGE_TAG="${STABLE_BRIDGE_TAG:-}"
TESTING_BRIDGE_TAG="${TESTING_BRIDGE_TAG:-}"
NIGHTLY_BRIDGE_TAG="${NIGHTLY_BRIDGE_TAG:-}"
# Once a zstd-only release exists, losing bridge configuration must never
# republish it to the legacy feed on the next automated site deployment.
printf '%s\n' "$all_releases" | STABLE_BRIDGE_TAG="$STABLE_BRIDGE_TAG" TESTING_BRIDGE_TAG="$TESTING_BRIDGE_TAG" \
  NIGHTLY_BRIDGE_TAG="$NIGHTLY_BRIDGE_TAG" bash "$(dirname "${BASH_SOURCE[0]}")/check-ota-bridge-config.sh"
if [ -n "$STABLE_BRIDGE_TAG$TESTING_BRIDGE_TAG$NIGHTLY_BRIDGE_TAG" ]; then
  for channel in stable testing nightly; do
    case "$channel" in
      stable) tag=$STABLE_BRIDGE_TAG ;;
      testing) tag=$TESTING_BRIDGE_TAG ;;
      nightly) tag=$NIGHTLY_BRIDGE_TAG ;;
    esac
    [ -n "$tag" ] || continue
    gh_api "${API_URL}/tags/${tag}" > "$map_releases/bridge-${channel}.json"
  done
  python3 "$(dirname "${BASH_SOURCE[0]}")/transition-firmware-index.py" \
    "$OUTDIR" "$map_releases" "$STABLE_BRIDGE_TAG" "$TESTING_BRIDGE_TAG" "$NIGHTLY_BRIDGE_TAG"
  echo "Firmware indexes split at the configured bridge releases"
else
  bash "$(dirname "${BASH_SOURCE[0]}")/prepare-v2-mirror.sh" "$OUTDIR"
fi
python3 "$(dirname "${BASH_SOURCE[0]}")/annotate-ota-v2.py" \
  "$OUTDIR/v2" "$(dirname "${BASH_SOURCE[0]}")/ota-v2-backfill.json"
echo "V2 indexes annotated with verified OTA capability metadata"

# Clients without the payload.zstd declaration reach zstd releases only through
# the channel's capability anchor, so it is fetched by tag like the bridges.
STABLE_CAPABILITY_TAG="${STABLE_CAPABILITY_TAG:-}"
TESTING_CAPABILITY_TAG="${TESTING_CAPABILITY_TAG:-}"
NIGHTLY_CAPABILITY_TAG="${NIGHTLY_CAPABILITY_TAG:-}"
for channel in stable testing nightly; do
  case "$channel" in
    stable) tag=$STABLE_CAPABILITY_TAG ;;
    testing) tag=$TESTING_CAPABILITY_TAG ;;
    nightly) tag=$NIGHTLY_CAPABILITY_TAG ;;
  esac
  [ -n "$tag" ] || continue
  gh_api "${API_URL}/tags/${tag}" > "$map_releases/anchor-${channel}.json"
done
python3 "$(dirname "${BASH_SOURCE[0]}")/capability-anchors.py" \
  "$OUTDIR/v2" "$map_releases" "$(dirname "${BASH_SOURCE[0]}")/ota-v2-backfill.json" \
  "$STABLE_CAPABILITY_TAG" "$TESTING_CAPABILITY_TAG" "$NIGHTLY_CAPABILITY_TAG"
