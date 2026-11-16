#!/usr/bin/env python3
"""Prepare v2 and pinned legacy map indexes together, without partial output."""
import importlib.util
import json
import sys
from pathlib import Path


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


producer = load("map_capability_index", "build-map-capability-index.py")
boundary = load("legacy_map_boundary", "build-legacy-map-boundary.py")


def prepare(current, attestations, pins):
    v2 = producer.build(current, attestations)
    legacy = boundary.build(current, pins)
    policies = attestations['assets']
    if not v2['regions']:
        raise ValueError('v2 map index must fully attest every region')
    for slug, region in v2['regions'].items():
        for kind in ('map', 'routing'):
            if region[kind] is None:
                pinned = legacy['maps-routing.json']['regions'][slug][kind]
                region[kind] = producer.describe(pinned, policies, slug, kind)
            if region[kind] is None:
                raise ValueError(f'{slug}: v2 map index must fully attest every region')
    return {**legacy, 'v2/maps-routing.json': v2}


def main():
    if len(sys.argv) != 5:
        raise SystemExit("usage: prepare-map-feeds.py CURRENT_JSON ATTESTATIONS_JSON BOUNDARY_JSON OUTPUT_DIRECTORY")
    current, attestations, pins, output = map(Path, sys.argv[1:])
    indexes = prepare(producer.read_json(current), producer.read_json(attestations), boundary.read_json(pins))
    output.mkdir(parents=True, exist_ok=True)
    for name, data in indexes.items():
        path = output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
