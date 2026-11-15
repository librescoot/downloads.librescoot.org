#!/usr/bin/env python3
"""Build a fail-closed map/routing v2 index from explicit asset attestations."""
import copy
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

SHA256 = re.compile(r"^[0-9a-f]{64}$")
TOKEN = re.compile(r"^[a-z0-9][a-z0-9.-]*$")


def read_json(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key {key!r}")
            result[key] = value
        return result
    return json.loads(path.read_text(), object_pairs_hook=unique)


def valid_asset(asset):
    if not isinstance(asset, dict):
        return False
    digest, size, url = asset.get("sha256"), asset.get("size"), asset.get("url")
    if not isinstance(digest, str) or not SHA256.fullmatch(digest):
        return False
    if not isinstance(size, int) or isinstance(size, bool) or size <= 0 or not isinstance(url, str):
        return False
    parsed = urlparse(url)
    return parsed.scheme == "https" and bool(parsed.hostname) and not parsed.username and not parsed.password and not parsed.fragment


def reject_source_requirements(value, label):
    if isinstance(value, dict) and any(isinstance(key, str) and key.casefold() == "requires" for key in value):
        raise ValueError(f"{label}: v1 source declares requirements that cannot be discarded")


def describe(asset, policies, region, kind, target=None):
    reject_source_requirements(asset, f"{region}: {kind}")
    if not valid_asset(asset):
        return None
    policy = policies.get(asset["sha256"])
    if policy is None:
        return None
    if not isinstance(policy, dict) or policy.get("region") != region or policy.get("kind") != kind:
        raise ValueError(f"{region}: inconsistent {kind} attestation")
    fmt, requires = policy.get("format"), policy.get("requires")
    if not isinstance(fmt, str) or not TOKEN.fullmatch(fmt):
        raise ValueError(f"{region}: invalid {kind} format")
    if not isinstance(requires, list) or not requires or any(not isinstance(item, str) or not TOKEN.fullmatch(item) for item in requires):
        raise ValueError(f"{region}: invalid {kind} requirements")
    if len(set(requires)) != len(requires) or f"{kind}.format.{fmt}" not in requires:
        raise ValueError(f"{region}: missing or duplicate {kind} format requirement")
    if target is not None and policy.get("target_sha256") != target:
        raise ValueError(f"{region}: {kind} target checksum differs from full asset")
    if kind == "routing-compressed" and asset.get("codec") != fmt:
        raise ValueError(f"{region}: compressed codec differs from attestation")
    if kind in ("map-delta", "routing-delta"):
        algorithm = policy.get("algorithm")
        if not isinstance(algorithm, str) or not TOKEN.fullmatch(algorithm) or asset.get("algorithm") != algorithm:
            raise ValueError(f"{region}: invalid delta algorithm")
        if f"patch.algorithm.{algorithm}" not in requires:
            raise ValueError(f"{region}: missing delta algorithm requirement")
        if not isinstance(asset.get("base_sha256"), str) or not SHA256.fullmatch(asset["base_sha256"]):
            raise ValueError(f"{region}: invalid delta base")
        if policy.get("base_sha256") != asset["base_sha256"]:
            raise ValueError(f"{region}: delta base differs from attestation")
    described = {**copy.deepcopy(asset), "region": region, "kind": kind, "format": fmt, "requires": list(requires)}
    if target is not None:
        described["target_sha256"] = target
    return described


def build(v1, attestations):
    if not isinstance(v1, dict) or v1.get("version") != 1 or not isinstance(v1.get("regions"), dict):
        raise ValueError("invalid v1 map/routing index")
    if not isinstance(attestations, dict) or attestations.get("version") != 1 or not isinstance(attestations.get("assets"), dict):
        raise ValueError("invalid tile capability attestations")
    reject_source_requirements(v1, "index")
    policies = attestations["assets"]
    regions = {}
    for slug, region in v1["regions"].items():
        if not isinstance(slug, str) or not isinstance(region, dict):
            raise ValueError("invalid map region")
        reject_source_requirements(region, slug)
        entry = {key: copy.deepcopy(value) for key, value in region.items() if key not in ("map", "routing")}
        for kind in ("map", "routing"):
            original = region.get(kind)
            full = describe(original, policies, slug, kind)
            if full is not None:
                full.pop("deltas", None)
                full.pop("compressed", None)
                deltas = original.get("deltas", [])
                if not isinstance(deltas, list):
                    raise ValueError(f"{slug}: invalid {kind} delta list")
                checked = [result for delta in deltas
                           if (result := describe(delta, policies, slug, f"{kind}-delta", full["sha256"])) is not None]
                if checked:
                    full["deltas"] = checked
                if kind == "routing" and isinstance(original.get("compressed"), dict):
                    compressed = describe(original["compressed"], policies, slug, "routing-compressed", full["sha256"])
                    if compressed is not None:
                        full["compressed"] = compressed
            entry[kind] = full
        regions[slug] = entry
    return {"version": 2, "regions": regions}


def main():
    if len(sys.argv) != 4:
        raise SystemExit("usage: build-map-capability-index.py V1_JSON ATTESTATIONS_JSON OUTPUT_JSON")
    v1, attestations, output = map(Path, sys.argv[1:])
    result = build(read_json(v1), read_json(attestations))
    if not any(region.get("map") and region.get("routing") for region in result["regions"].values()):
        raise ValueError("no fully attested map and routing region")
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
