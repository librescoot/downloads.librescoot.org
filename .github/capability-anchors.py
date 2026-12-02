#!/usr/bin/env python3
"""Retain each channel's capability anchor in v2 and refuse unanchored zstd feeds.

A client whose image does not declare payload.zstd can only install gzip
releases. The anchor is the gzip release that adds the declaration, so it must
stay reachable in v2 for as long as that channel offers zstd releases.
"""
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


transition = load("transition_firmware_index", "transition-firmware-index.py")
annotate = load("annotate_ota_v2", "annotate-ota-v2.py")

CHANNELS = transition.CHANNELS
LEGACY_CAPABILITIES = {"artifact.mender-v3", "payload.gzip"}


def variable(channel):
    return f"OTA_{channel.upper()}_CAPABILITY_TAG"


def is_zstd(release):
    return any(isinstance(a, dict) and isinstance(a.get("name"), str) and a["name"].endswith(".ota-zstd.json")
               for a in release.get("assets") or [])


def validate_anchor(channel, release, tag, backfill, fetch=annotate.fetch_metadata):
    entry = transition.validate_pinned_release(channel, release, tag, "capability anchor")
    # Unlike ordinary history, an anchor without verified metadata is unusable.
    annotate.annotate_release(entry, backfill, fetch)
    for board in ("mdb", "dbc"):
        name = f"librescoot-unu-{board}-{tag}.mender"
        policy = next(a for a in entry["assets"] if a["name"] == name).get("ota")
        if (not isinstance(policy, dict) or policy.get("kind") != "full" or
                policy.get("payload_compression") != "gzip" or not set(policy["requires"]) <= LEGACY_CAPABILITIES):
            raise ValueError(f"{channel}: capability anchor {name} is not installable without payload.zstd")
    return entry


def apply(indexes, anchors):
    result = {}
    for channel in CHANNELS:
        entries = indexes[channel]
        if not isinstance(entries, list) or not all(isinstance(r, dict) for r in entries):
            raise ValueError(f"{channel}: v2 index must be a list of releases")
        if channel in anchors:
            anchor = anchors[channel]
            entries = [r for r in entries if r.get("tag_name") != anchor["tag_name"]] + [anchor]
            entries.sort(key=lambda r: r.get("published_at") or "", reverse=True)
        zstd = [r.get("tag_name") for r in entries if is_zstd(r)]
        if zstd and channel not in anchors:
            raise ValueError(f"{channel}: v2 feed offers zstd release {zstd[0]} but no capability anchor is "
                             f"configured; publish a gzip release that declares payload.zstd and pin it as "
                             f"{variable(channel)}")
        result[channel] = entries
    return result


def main():
    if len(sys.argv) != 7:
        raise SystemExit("usage: capability-anchors.py V2_DIR ANCHOR_DIR BACKFILL_JSON "
                         "STABLE_ANCHOR TESTING_ANCHOR NIGHTLY_ANCHOR")
    v2 = Path(sys.argv[1])
    anchor_dir = Path(sys.argv[2])
    backfill = annotate.read_json(Path(sys.argv[3]).read_bytes())
    tags = {c: tag for c, tag in zip(CHANNELS, sys.argv[4:]) if tag}
    indexes = {c: annotate.read_json((v2 / f"{c}.json").read_bytes()) for c in CHANNELS}
    anchors = {c: validate_anchor(c, json.loads((anchor_dir / f"anchor-{c}.json").read_text()), tag, backfill)
               for c, tag in tags.items()}
    feeds = apply(indexes, anchors)
    bridge_path = v2 / "bridge.json"
    bridge = annotate.read_json(bridge_path.read_bytes()) if bridge_path.exists() else None
    pinned = bridge.get("bridges", {}) if isinstance(bridge, dict) else {}
    for channel in anchors:
        # Unpinned v2 lists must mirror legacy, which has no room for an anchor.
        if channel not in pinned:
            raise ValueError(f"{channel}: capability anchor requires the channel's bridge pin")
    for channel in CHANNELS:
        (v2 / f"{channel}.json").write_text(json.dumps(feeds[channel], indent=2) + "\n")
    if bridge is not None:
        bridge["capability_anchors"] = anchors
        bridge_path.write_text(json.dumps(bridge, indent=2) + "\n")
    for channel in CHANNELS:
        print(f"{channel}: capability anchor {tags.get(channel, 'not configured')}")


if __name__ == "__main__":
    try:
        main()
    except ValueError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        sys.exit(1)
