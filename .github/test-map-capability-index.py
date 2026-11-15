import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

path = Path(__file__).with_name('build-map-capability-index.py')
spec = importlib.util.spec_from_file_location('map_capability_index', path)
index = importlib.util.module_from_spec(spec)
spec.loader.exec_module(index)


def asset(name, digest, **extra):
    return {'url': 'https://example.test/' + name, 'size': 100, 'sha256': digest * 64,
            'version': 'tiles-20261101T000000Z', **extra}


def policy(region, kind, fmt, **extra):
    return {'region': region, 'kind': kind, 'format': fmt,
            'requires': [f'{kind}.format.{fmt}'], **extra}


class MapCapabilityIndexTest(unittest.TestCase):
    def setUp(self):
        self.v1 = {'version': 1, 'regions': {'graz': {'country': 'AT', 'name': 'Graz',
            'map': asset('graz.mbtiles', 'a', deltas=[asset('map.hdelta', 'c', algorithm='hdiffpatch', base_sha256='d' * 64)]),
            'routing': asset('graz.tar', 'b', compressed=asset('graz.tar.zst', 'e', codec='zstd'))}}}
        self.policies = {'version': 1, 'assets': {
            'a' * 64: policy('graz', 'map', 'mbtiles-mvt-v1'),
            'b' * 64: policy('graz', 'routing', 'valhalla-3.6.3'),
            'c' * 64: policy('graz', 'map-delta', 'mbtiles-canonical-v1', algorithm='hdiffpatch',
                             requires=['map-delta.format.mbtiles-canonical-v1', 'patch.algorithm.hdiffpatch'],
                             target_sha256='a' * 64, base_sha256='d' * 64),
            'e' * 64: policy('graz', 'routing-compressed', 'zstd', target_sha256='b' * 64),
        }}

    def test_attested_assets_include_explicit_format_requirements(self):
        before = copy.deepcopy(self.v1)
        v2 = index.build(self.v1, self.policies)
        self.assertEqual(v2['version'], 2)
        region = v2['regions']['graz']
        self.assertEqual(region['map']['requires'], ['map.format.mbtiles-mvt-v1'])
        self.assertEqual((region['map']['region'], region['map']['kind']), ('graz', 'map'))
        self.assertEqual((region['routing']['region'], region['routing']['kind']), ('graz', 'routing'))
        self.assertEqual(region['routing']['requires'], ['routing.format.valhalla-3.6.3'])
        self.assertEqual(region['map']['deltas'][0]['requires'], ['map-delta.format.mbtiles-canonical-v1', 'patch.algorithm.hdiffpatch'])
        self.assertEqual(region['routing']['compressed']['requires'], ['routing-compressed.format.zstd'])
        self.assertEqual(region['map']['deltas'][0]['target_sha256'], 'a' * 64)
        self.assertEqual(region['routing']['compressed']['target_sha256'], 'b' * 64)
        self.assertEqual(self.v1, before)

    def test_missing_attestation_never_guesses_format(self):
        self.policies['assets'].pop('a' * 64)
        self.policies['assets'].pop('e' * 64)
        region = index.build(self.v1, self.policies)['regions']['graz']
        self.assertIsNone(region['map'])
        self.assertNotIn('compressed', region['routing'])

    def test_rejects_wrong_region_omitted_format_or_unknown_target(self):
        mutations = [
            lambda a: a['a' * 64].update(region='vienna'),
            lambda a: a['a' * 64].update(requires=['future.optional']),
            lambda a: a['c' * 64].update(target_sha256='f' * 64),
            lambda a: a['c' * 64].update(requires=['map-delta.format.mbtiles-canonical-v1']),
            lambda a: a['c' * 64].update(base_sha256='f' * 64),
            lambda a: a['e' * 64].update(format='brotli', requires=['routing-compressed.format.brotli']),
        ]
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                policies = copy.deepcopy(self.policies)
                mutate(policies['assets'])
                with self.assertRaises(ValueError):
                    index.build(self.v1, policies)

    def test_unknown_extra_requirements_are_retained_for_clients_to_reject(self):
        self.policies['assets']['a' * 64]['requires'].append('future.decoder-v7')
        region = index.build(self.v1, self.policies)['regions']['graz']
        self.assertIn('future.decoder-v7', region['map']['requires'])

    def test_cli_refuses_empty_index_and_duplicate_attestation_keys(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            source, policies, output = root / 'source.json', root / 'policies.json', root / 'output.json'
            source.write_text(json.dumps(self.v1))
            policies.write_text('{"version":1,"assets":{}}')
            result = subprocess.run(['python3', str(path), str(source), str(policies), str(output)], capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(output.exists())
            policies.write_text('{"version":1,"version":1,"assets":{}}')
            result = subprocess.run(['python3', str(path), str(source), str(policies), str(output)], capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b'duplicate JSON key', result.stderr)
            self.assertFalse(output.exists())

    def test_source_requirements_are_never_discarded(self):
        for path in ((), ('regions', 'graz'), ('regions', 'graz', 'map'),
                     ('regions', 'graz', 'map', 'deltas', 0),
                     ('regions', 'graz', 'routing', 'compressed')):
            for key in ('requires', 'Requires'):
                with self.subTest(path=path, key=key):
                    source = copy.deepcopy(self.v1)
                    value = source
                    for part in path:
                        value = value[part]
                    value[key] = ['future.codec']
                    with self.assertRaisesRegex(ValueError, 'cannot be discarded'):
                        index.build(source, self.policies)

    def test_missing_digest_or_invalid_url_is_not_offered(self):
        for mutate in (lambda a: a.update(sha256=None), lambda a: a.update(url='http://example.test/a'), lambda a: a.update(size=0)):
            with self.subTest(mutate=mutate):
                v1 = copy.deepcopy(self.v1)
                mutate(v1['regions']['graz']['map'])
                self.assertIsNone(index.build(v1, self.policies)['regions']['graz']['map'])


if __name__ == '__main__':
    unittest.main()
