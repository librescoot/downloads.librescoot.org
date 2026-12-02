#!/usr/bin/env python3
"""Split firmware indexes at the configured channel bridges."""
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

CHANNELS = ("stable", "testing", "nightly")


def validate_pinned_release(channel, release, tag, role):
    """Validate a gzip release fetched by exact tag and convert it to index form."""
    if not isinstance(release, dict) or release.get("tag_name") != tag or release.get("draft") is not False:
        raise ValueError(f"{channel}: {role} tag is missing, unpublished or mismatched")
    if channel == "stable":
        if not re.fullmatch(r"v\d+\.\d+\.\d+", tag) or release.get("prerelease") is not False:
            raise ValueError(f"stable {role} must be a published stable release")
    elif not re.fullmatch(rf"{channel}-\d{{8}}T\d{{6}}", tag) or release.get("prerelease") is not True:
        raise ValueError(f"{channel}: invalid {role} tag or release channel")
    if not isinstance(release.get("published_at"), str) or not release["published_at"].endswith("Z"):
        raise ValueError(f"{channel}: {role} lacks published timestamp")
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise ValueError(f"{channel}: {role} has no assets")
    names = set()
    converted = []
    for asset in assets:
        name = asset.get("name", "")
        if not isinstance(name, str) or not name or name in names:
            raise ValueError(f"{channel}: invalid or duplicate asset name")
        names.add(name)
        digest = asset.get("digest") or ""
        sha = digest.removeprefix("sha256:") if digest.startswith("sha256:") else None
        converted.append({"name": name, "size": asset.get("size"), "sha256": sha, "url": asset.get("browser_download_url")})
    if any(a["name"].endswith(".ota-zstd.json") for a in converted):
        raise ValueError(f"{channel}: {role} release is marked zstd-only")
    for board in ("mdb", "dbc"):
        expected = f"librescoot-unu-{board}-{tag}.mender"
        matches = [a for a in converted if a["name"] == expected]
        if len(matches) != 1:
            raise ValueError(f"{channel}: missing {role} artifact {expected}")
        asset = matches[0]
        if not isinstance(asset["size"], int) or asset["size"] <= 0 or not re.fullmatch(r"[a-f0-9]{64}", asset["sha256"] or ""):
            raise ValueError(f"{channel}: {role} artifact lacks size or SHA-256")
        parsed = urlparse(asset["url"] or "")
        if (parsed.scheme != "https" or parsed.hostname != "github.com" or
                parsed.path != f"/librescoot/librescoot/releases/download/{tag}/{expected}" or
                parsed.query or parsed.fragment):
            raise ValueError(f"{channel}: {role} artifact URL does not match its release")
    return {"tag_name": tag, "published_at": release["published_at"], "prerelease": release["prerelease"], "assets": converted}


def validate_bridge(channel, bridge, tag):
    if channel == "stable" and tag != "v1.4.3":
        raise ValueError("stable bridge must be published stable v1.4.3")
    return validate_pinned_release(channel, bridge, tag, "bridge")


def transition(indexes, latest, bridges, tags):
    if (set(indexes) != set(CHANNELS) or set(bridges) != set(tags) or
            not {"stable", "testing"} <= set(tags) <= set(CHANNELS)):
        raise ValueError("stable and testing bridge pins are required; nightly is optional")
    anchors = {c: validate_bridge(c, bridges[c], tags[c]) for c in tags}
    legacy = {}
    for channel in CHANNELS:
        entries = indexes[channel]
        if not isinstance(entries, list):
            raise ValueError(f"{channel}: index must be a list")
        if channel in anchors:
            # The exact bridge survives the rolling window; only older entries
            # can remain as legacy delta hops.
            anchor = anchors[channel]
            older = [r for r in entries if r.get("tag_name") != tags[channel] and
                     isinstance(r.get("published_at"), str) and r["published_at"] < anchor["published_at"]]
            legacy[channel] = [anchor, *older][:30]
        else:
            legacy[channel] = entries
        if any(any(a.get("name", "").endswith(".ota-zstd.json") for a in r.get("assets", [])) for r in legacy[channel]):
            raise ValueError(f"{channel}: zstd-only release would be exposed on the legacy feed")
    if not isinstance(latest, dict) or not isinstance(latest.get("bootstrap"), dict):
        raise ValueError("latest index has no bootstrap release")
    legacy_latest = dict(latest)
    legacy_latest.update(anchors)
    return legacy, legacy_latest


def main():
    if len(sys.argv) != 6:
        raise SystemExit("usage: transition-firmware-index.py OUTDIR BRIDGE_DIR STABLE_BRIDGE TESTING_BRIDGE NIGHTLY_BRIDGE")
    out = Path(sys.argv[1])
    bridge_dir = Path(sys.argv[2])
    tags = {c: tag for c, tag in zip(CHANNELS, sys.argv[3:]) if tag}
    indexes = {c: json.loads((out / f"{c}.json").read_text()) for c in CHANNELS}
    latest = json.loads((out / "latest.json").read_text())
    bridges = {c: json.loads((bridge_dir / f"bridge-{c}.json").read_text()) for c in tags}
    legacy, legacy_latest = transition(indexes, latest, bridges, tags)
    v2 = out / "v2"
    v2.mkdir(exist_ok=True)
    for channel in CHANNELS:
        v2_entries = list(indexes[channel])
        if channel in tags:
            positions = [i for i, release in enumerate(v2_entries) if release.get("tag_name") == tags[channel]]
            if len(positions) > 1:
                raise ValueError(f"{channel}: duplicate bridge in v2 history")
            if positions:
                v2_entries[positions[0]] = legacy[channel][0]
            else:
                v2_entries.append(legacy[channel][0])
        (v2 / f"{channel}.json").write_text(json.dumps(v2_entries, indent=2) + "\n")
    (v2 / "latest.json").write_text(json.dumps(latest, indent=2) + "\n")
    (v2 / "bridge.json").write_text(json.dumps({"version": 1, "bridges": {c: legacy[c][0] for c in tags}}, indent=2) + "\n")
    for channel in CHANNELS:
        (out / f"{channel}.json").write_text(json.dumps(legacy[channel], indent=2) + "\n")
    (out / "latest.json").write_text(json.dumps(legacy_latest, indent=2) + "\n")


if __name__ == "__main__":
    main()
