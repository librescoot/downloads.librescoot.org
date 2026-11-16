import copy
import importlib.util
from pathlib import Path
import unittest

HERE = Path(__file__).parent
spec = importlib.util.spec_from_file_location('derive', HERE / 'derive-map-attestations.py')
derive = importlib.util.module_from_spec(spec)
spec.loader.exec_module(derive)


def asset(digest, version='tiles-20261108T194315Z'):
    return {'url': 'https://example.test/' + digest, 'size': 100, 'sha256': digest * 64, 'version': version}


class DeriveMapAttestationsTest(unittest.TestCase):
    def setUp(self):
        self.index = {'version': 1, 'regions': {'graz': {
            'map': {**asset('a'), 'deltas': [{**asset('c'), 'algorithm': 'hdiffpatch', 'base_sha256': 'd' * 64}]},
            'routing': {**asset('b'), 'compressed': {**asset('e'), 'codec': 'zstd'},
                        'deltas': [{**asset('f'), 'algorithm': 'hdiffpatch', 'base_sha256': '1' * 64}]}}}}
        self.explicit = {'version': 1, 'assets': {}}
        self.trusted = {'version': 1, 'producers': {'osm-tiles': {'1' * 40: 'mbtiles-mvt-v1'},
                                                     'valhalla-tiles': {'2' * 40: 'valhalla-3.6.3'}}}
        self.refs = {'osm-tiles': {'tiles-20261108T194315Z': '1' * 40},
                     'valhalla-tiles': {'tiles-20261108T194315Z': '2' * 40}}

    def test_verified_producer_commit_binds_full_and_derivatives(self):
        result = derive.derive(self.index, self.explicit, self.trusted, self.refs)['assets']
        self.assertEqual(len(result), 5)
        self.assertEqual(result['a' * 64]['requires'], ['map.format.mbtiles-mvt-v1'])
        self.assertEqual(result['e' * 64]['target_sha256'], 'b' * 64)
        self.assertEqual(result['c' * 64]['target_sha256'], 'a' * 64)
        self.assertEqual(result['c' * 64]['base_sha256'], 'd' * 64)
        self.assertEqual(result['c' * 64]['requires'], ['map-delta.format.mbtiles-canonical-v1', 'patch.algorithm.hdiffpatch'])
        self.assertEqual(result['f' * 64]['requires'], ['routing-delta.format.valhalla-3.6.3', 'patch.algorithm.hdiffpatch'])
        self.assertEqual(self.explicit['assets'], {})

    def test_unrecognized_tag_commit_never_attests(self):
        self.refs['osm-tiles']['tiles-20261108T194315Z'] = '3' * 40
        del self.refs['valhalla-tiles']['tiles-20261108T194315Z']
        self.assertEqual(derive.derive(self.index, self.explicit, self.trusted, self.refs)['assets'], {})

    def test_explicit_policy_conflict_fails_closed(self):
        self.explicit['assets']['a' * 64] = {'region': 'wrong'}
        with self.assertRaisesRegex(ValueError, 'conflicting attestation'):
            derive.derive(self.index, self.explicit, self.trusted, self.refs)

    def test_unknown_codec_or_algorithm_is_not_guessed(self):
        self.index['regions']['graz']['routing']['compressed']['codec'] = 'future'
        self.index['regions']['graz']['map']['deltas'][0]['algorithm'] = 'future'
        result = derive.derive(self.index, self.explicit, self.trusted, self.refs)['assets']
        self.assertNotIn('e' * 64, result)
        self.assertNotIn('c' * 64, result)
        self.assertIn('a' * 64, result)


if __name__ == '__main__':
    unittest.main()
