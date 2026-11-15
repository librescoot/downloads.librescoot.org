import copy
import importlib.util
from pathlib import Path
import unittest

path = Path(__file__).with_name('build-legacy-map-boundary.py')
spec = importlib.util.spec_from_file_location('legacy_map_boundary', path)
index = importlib.util.module_from_spec(spec)
spec.loader.exec_module(index)


def pinned(slug, kind, digest):
    version = 'tiles-20261101T000000Z'
    repo = 'osm-tiles' if kind == 'map' else 'valhalla-tiles'
    name = f'tiles_{slug}.mbtiles' if kind == 'map' else f'valhalla_tiles_{slug}.tar'
    return {'url': f'https://github.com/librescoot/{repo}/releases/download/{version}/{name}',
            'size': 100, 'sha256': digest * 64, 'version': version,
            'deltas': [{'url': 'unsafe'}], 'compressed': {'url': 'unsafe'}}


class LegacyBoundaryTest(unittest.TestCase):
    def setUp(self):
        self.current = {'version': 1, 'regions': {'graz': {'country': 'AT', 'name': 'Graz',
            'map': {'url': 'https://example.test/new-map'}, 'routing': {'url': 'https://example.test/new-route'}}}}
        self.boundary = {'version': 1, 'regions': {'graz': {
            'map': pinned('graz', 'map', 'a'), 'routing': pinned('graz', 'routing', 'b')}}}

    def test_all_legacy_indexes_are_capped_to_same_full_assets(self):
        before = copy.deepcopy(self.current), copy.deepcopy(self.boundary)
        result = index.build(self.current, self.boundary)
        region = result['maps-routing.json']['regions']['graz']
        self.assertEqual(region['country'], 'AT')
        self.assertEqual(region['map']['sha256'], 'a' * 64)
        self.assertEqual(region['routing']['sha256'], 'b' * 64)
        self.assertNotIn('deltas', region['map'])
        self.assertNotIn('compressed', region['routing'])
        self.assertEqual(result['tiles.json']['graz']['map'], region['map'])
        self.assertEqual(result['tiles.json']['graz']['valhalla'], region['routing'])
        self.assertEqual(result['osm-tiles.json'][0]['name'], 'tiles_graz.mbtiles')
        self.assertEqual(result['valhalla-tiles.json'][0]['name'], 'valhalla_tiles_graz.tar')
        self.assertEqual((self.current, self.boundary), before)

    def test_requires_complete_exact_region_coverage(self):
        self.current['regions']['new-region'] = {'map': None, 'routing': None}
        with self.assertRaisesRegex(ValueError, 'cover exactly'):
            index.build(self.current, self.boundary)
        self.current['regions'].pop('new-region')
        self.boundary['regions']['graz'].pop('routing')
        with self.assertRaisesRegex(ValueError, 'missing pinned routing'):
            index.build(self.current, self.boundary)

    def test_rejects_region_level_requirements(self):
        self.current['regions']['graz']['requires'] = ['future.feature']
        with self.assertRaisesRegex(ValueError, 'region has requirements'):
            index.build(self.current, self.boundary)

    def test_refuses_invalid_or_unpinned_assets(self):
        changes = [lambda x: x.update(sha256=None), lambda x: x.update(size=0),
                   lambda x: x.update(version='latest'),
                   lambda x: x.update(requires=['future.format']),
                   lambda x: x.update(Requires=None),
                   lambda x: x.update(url=x['url'].replace('tiles_graz', 'tiles_vienna')),
                   lambda x: x.update(url=x['url'].replace('https://', 'http://'))]
        for change in changes:
            with self.subTest(change=change):
                boundary = copy.deepcopy(self.boundary)
                change(boundary['regions']['graz']['map'])
                with self.assertRaises(ValueError):
                    index.build(self.current, boundary)


if __name__ == '__main__':
    unittest.main()
