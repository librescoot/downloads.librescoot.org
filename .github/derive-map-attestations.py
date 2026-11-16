#!/usr/bin/env python3
"""Bind producer-defined tile capabilities to assets from reviewed commits."""
import copy
import importlib.util
import json
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location('map_capability_index', Path(__file__).with_name('build-map-capability-index.py'))
producer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(producer)


def derive(index, explicit, trusted, tag_commits):
    if not isinstance(explicit, dict) or explicit.get('version') != 1 or not isinstance(explicit.get('assets'), dict):
        raise ValueError('invalid explicit map attestations')
    result = copy.deepcopy(explicit)
    policies = result['assets']
    if not isinstance(index, dict) or index.get('version') != 1 or not isinstance(index.get('regions'), dict):
        raise ValueError('invalid map index')
    if not isinstance(trusted, dict) or trusted.get('version') != 1 or not isinstance(trusted.get('producers'), dict):
        raise ValueError('invalid trusted map producers')
    if not isinstance(tag_commits, dict):
        raise ValueError('invalid tag references')

    def add(asset, policy):
        if not producer.valid_asset(asset):
            return
        digest = asset['sha256']
        prior = policies.get(digest)
        if prior is not None and prior != policy:
            raise ValueError(f'conflicting attestation for {digest}')
        policies[digest] = policy

    for slug, region in index['regions'].items():
        if not isinstance(slug, str) or not isinstance(region, dict):
            raise ValueError('invalid map region')
        for kind, repo in [('map', 'osm-tiles'), ('routing', 'valhalla-tiles')]:
            asset = region.get(kind)
            if not isinstance(asset, dict):
                continue
            tag = asset.get('version')
            refs = tag_commits.get(repo, {})
            if not isinstance(refs, dict) or not isinstance(tag, str):
                continue
            sha = refs.get(tag)
            known = trusted['producers'].get(repo, {})
            if not isinstance(known, dict) or sha not in known:
                continue
            fmt = known[sha]
            if fmt != ('mbtiles-mvt-v1' if kind == 'map' else 'valhalla-3.6.3'):
                raise ValueError(f'{repo}: unsupported producer format')
            base = {'region': slug, 'kind': kind, 'format': fmt, 'requires': [f'{kind}.format.{fmt}']}
            add(asset, base)
            if not producer.valid_asset(asset):
                continue
            if kind == 'routing' and isinstance(asset.get('compressed'), dict):
                packed = asset['compressed']
                if packed.get('codec') == 'zstd':
                    add(packed, {'region': slug, 'kind': 'routing-compressed', 'format': 'zstd',
                                 'requires': ['routing-compressed.format.zstd'], 'target_sha256': asset['sha256']})
            deltas = asset.get('deltas', [])
            if not isinstance(deltas, list):
                raise ValueError(f'{slug}: invalid delta list')
            for delta in deltas:
                if not isinstance(delta, dict) or delta.get('algorithm') != 'hdiffpatch':
                    continue
                base_sha = delta.get('base_sha256')
                if not isinstance(base_sha, str) or not producer.SHA256.fullmatch(base_sha):
                    continue
                delta_kind = f'{kind}-delta'
                delta_fmt = 'mbtiles-canonical-v1' if kind == 'map' else fmt
                add(delta, {'region': slug, 'kind': delta_kind, 'format': delta_fmt,
                            'algorithm': 'hdiffpatch', 'base_sha256': base_sha,
                            'target_sha256': asset['sha256'],
                            'requires': [f'{delta_kind}.format.{delta_fmt}', 'patch.algorithm.hdiffpatch']})
    return result


def main():
    if len(sys.argv) != 6:
        raise SystemExit('usage: derive-map-attestations.py INDEX EXPLICIT TRUSTED TAG_COMMITS OUTPUT')
    index, explicit, trusted, refs, output = map(Path, sys.argv[1:])
    result = derive(producer.read_json(index), producer.read_json(explicit),
                    producer.read_json(trusted), producer.read_json(refs))
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')


if __name__ == '__main__':
    main()
