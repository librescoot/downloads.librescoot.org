import copy
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).parent
spec = importlib.util.spec_from_file_location('feeds', HERE / 'prepare-map-feeds.py')
feeds = importlib.util.module_from_spec(spec)
spec.loader.exec_module(feeds)


def asset(slug, kind, digest):
    version = 'tiles-20261101T000000Z'
    repo = 'osm-tiles' if kind == 'map' else 'valhalla-tiles'
    name = f'tiles_{slug}.mbtiles' if kind == 'map' else f'valhalla_tiles_{slug}.tar'
    return {'url': f'https://github.com/librescoot/{repo}/releases/download/{version}/{name}',
            'version': version, 'size': 100, 'sha256': digest * 64}


class PrepareMapFeedsTest(unittest.TestCase):
    def setUp(self):
        self.current = {'version': 1, 'regions': {'graz': {'name': 'Graz',
            'map': asset('graz', 'map', 'a'), 'routing': asset('graz', 'routing', 'b')}}}
        self.pins = copy.deepcopy(self.current)
        self.pins['regions']['graz']['map'] = asset('graz', 'map', 'c')
        self.attestations = {'version': 1, 'assets': {
            'a' * 64: {'region': 'graz', 'kind': 'map', 'format': 'mbtiles-mvt-v1',
                        'requires': ['map.format.mbtiles-mvt-v1']},
            'b' * 64: {'region': 'graz', 'kind': 'routing', 'format': 'valhalla-3.6.3',
                        'requires': ['routing.format.valhalla-3.6.3']}}}

    def test_v2_and_all_legacy_indexes_use_their_respective_assets(self):
        result = feeds.prepare(self.current, self.attestations, self.pins)
        self.assertEqual(result['v2/maps-routing.json']['regions']['graz']['map']['sha256'], 'a' * 64)
        self.assertEqual(result['maps-routing.json']['regions']['graz']['map']['sha256'], 'c' * 64)
        self.assertEqual(result['tiles.json']['graz']['map']['sha256'], 'c' * 64)
        self.assertEqual(result['osm-tiles.json'][0]['sha256'], 'c' * 64)
        self.assertEqual(result['valhalla-tiles.json'][0]['sha256'], 'b' * 64)

    def test_unattested_new_asset_keeps_attested_pinned_full_asset(self):
        self.attestations['assets']['c' * 64] = {
            'region': 'graz', 'kind': 'map', 'format': 'mbtiles-mvt-v1',
            'requires': ['map.format.mbtiles-mvt-v1']}
        del self.attestations['assets']['a' * 64]
        result = feeds.prepare(self.current, self.attestations, self.pins)
        self.assertEqual(result['v2/maps-routing.json']['regions']['graz']['map']['sha256'], 'c' * 64)
        self.assertEqual(result['maps-routing.json']['regions']['graz']['map']['sha256'], 'c' * 64)

    def test_partially_attested_region_refuses_publication(self):
        del self.attestations['assets']['b' * 64]
        with self.assertRaisesRegex(ValueError, 'fully attest every region'):
            feeds.prepare(self.current, self.attestations, self.pins)

    def test_missing_pins_or_complete_attestations_refuse_all_output(self):
        for invalid in ('pins', 'attestations'):
            with self.subTest(invalid=invalid), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                pins, attestations = copy.deepcopy(self.pins), copy.deepcopy(self.attestations)
                if invalid == 'pins':
                    pins['regions'].clear()
                else:
                    attestations['assets'].clear()
                for name, value in [('current', self.current), ('pins', pins), ('attestations', attestations)]:
                    (root / name).write_text(json.dumps(value))
                output = root / 'output'
                proc = subprocess.run([sys.executable, str(HERE / 'prepare-map-feeds.py'),
                    str(root / 'current'), str(root / 'attestations'), str(root / 'pins'), str(output)],
                    capture_output=True)
                self.assertNotEqual(proc.returncode, 0)
                self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()
