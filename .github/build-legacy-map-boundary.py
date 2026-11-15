#!/usr/bin/env python3
"""Build legacy tile indexes from explicit per-region compatible anchors."""
import copy
import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

SHA256 = re.compile(r"^[0-9a-f]{64}$")
REGION = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def read_json(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key {key!r}")
            result[key] = value
        return result
    return json.loads(path.read_text(), object_pairs_hook=unique)


def pinned_asset(asset, slug, kind):
    if not isinstance(asset, dict):
        raise ValueError(f"{slug}: missing pinned {kind} asset")
    if any(isinstance(key, str) and key.casefold() == "requires" for key in asset):
        raise ValueError(f"{slug}: pinned {kind} has requirements legacy clients cannot enforce")
    digest, size, url, version = (asset.get(k) for k in ("sha256", "size", "url", "version"))
    if not isinstance(digest, str) or not SHA256.fullmatch(digest):
        raise ValueError(f"{slug}: invalid pinned {kind} digest")
    if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
        raise ValueError(f"{slug}: invalid pinned {kind} size")
    if not isinstance(version, str) or not re.fullmatch(r"tiles-[A-Za-z0-9]+", version):
        raise ValueError(f"{slug}: invalid pinned {kind} version")
    if not isinstance(url, str):
        raise ValueError(f"{slug}: invalid pinned {kind} URL")
    parsed = urlparse(url)
    repo = "osm-tiles" if kind == "map" else "valhalla-tiles"
    name = f"tiles_{slug}.mbtiles" if kind == "map" else f"valhalla_tiles_{slug}.tar"
    expected = f"/librescoot/{repo}/releases/download/{version}/{name}"
    if (parsed.scheme != "https" or parsed.netloc != "github.com" or parsed.username or parsed.password or
            parsed.query or parsed.fragment or unquote(parsed.path) != expected):
        raise ValueError(f"{slug}: pinned {kind} URL does not match its release and region")
    # Legacy anchors are full images only. Optional compressed variants and
    # deltas need separate compatibility evidence and are not copied blindly.
    result = {key: copy.deepcopy(value) for key, value in asset.items()
              if key in ("url", "size", "sha256", "version", "updated_at")}
    return name, result


def build(current, boundary):
    if not isinstance(current, dict) or current.get("version") != 1 or not isinstance(current.get("regions"), dict):
        raise ValueError("invalid current map/routing index")
    if not isinstance(boundary, dict) or boundary.get("version") != 1 or not isinstance(boundary.get("regions"), dict):
        raise ValueError("invalid legacy map/routing boundary")
    regions = current["regions"]
    pins = boundary["regions"]
    if not regions or set(regions) != set(pins):
        raise ValueError("legacy boundary must cover exactly the current regions")
    maps, routes, legacy, tiles = [], [], {}, {}
    for slug in sorted(regions):
        metadata, pin = regions[slug], pins[slug]
        if not isinstance(slug, str) or not REGION.fullmatch(slug) or not isinstance(metadata, dict) or not isinstance(pin, dict):
            raise ValueError("invalid legacy region")
        if any(isinstance(key, str) and key.casefold() == "requires" for key in metadata):
            raise ValueError(f"{slug}: region has requirements legacy clients cannot enforce")
        map_name, map_asset = pinned_asset(pin.get("map"), slug, "map")
        route_name, route_asset = pinned_asset(pin.get("routing"), slug, "routing")
        maps.append({"name": map_name, **map_asset})
        routes.append({"name": route_name, **route_asset})
        legacy[slug] = {**{k: copy.deepcopy(v) for k, v in metadata.items() if k not in ("map", "routing")},
                        "map": map_asset, "routing": route_asset}
        tiles[slug] = {"map": map_asset, "valhalla": route_asset}
    return {"maps-routing.json": {"version": 1, "regions": legacy}, "tiles.json": tiles,
            "osm-tiles.json": maps, "valhalla-tiles.json": routes}


def main():
    if len(sys.argv) != 4:
        raise SystemExit("usage: build-legacy-map-boundary.py CURRENT_JSON BOUNDARY_JSON OUTPUT_DIRECTORY")
    current, boundary, output = map(Path, sys.argv[1:])
    indexes = build(read_json(current), read_json(boundary))
    output.mkdir(parents=True, exist_ok=True)
    for name, data in indexes.items():
        (output / name).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
