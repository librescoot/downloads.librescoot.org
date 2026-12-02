#!/usr/bin/env python3
import copy
import hashlib
import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

path = Path(__file__).with_name('capability-anchors.py')
spec = importlib.util.spec_from_file_location('capability_anchors', path)
anchors = importlib.util.module_from_spec(spec)
spec.loader.exec_module(anchors)

TAG = 'nightly-20261202T124610'
BASE = 'https://github.com/librescoot/librescoot/releases/download'


def image(board, tag):
    return f'librescoot-unu-{board}-{tag}.mender'


def metadata(tag, compression='gzip'):
    return {'version': 1, 'tag': tag, 'assets': {image(board, tag): {
        'size': 100, 'sha256': 'a' * 64, 'ota': {
            'schema': 1, 'kind': 'full', 'variant': f'unu-{board}', 'artifact': f'release-{tag}',
            'payload_compression': compression, 'requires': ['artifact.mender-v3', f'payload.{compression}']}}
        for board in ('mdb', 'dbc')}}


def github_release(tag, published='2026-12-02T12:54:34Z', sidecar=None):
    """A release as returned by the GitHub API for an exact tag."""
    assets = [{'name': image(board, tag), 'size': 100, 'digest': 'sha256:' + 'a' * 64,
               'browser_download_url': f'{BASE}/{tag}/{image(board, tag)}'} for board in ('mdb', 'dbc')]
    if sidecar is not None:
        name = f'librescoot-{tag}.ota-v2.json'
        assets.append({'name': name, 'size': len(sidecar), 'digest': 'sha256:' + hashlib.sha256(sidecar).hexdigest(),
                       'browser_download_url': f'{BASE}/{tag}/{name}'})
    return {'tag_name': tag, 'draft': False, 'prerelease': not tag.startswith('v'),
            'published_at': published, 'assets': assets}


def entry(tag, published, zstd=False):
    assets = [{'name': image('mdb', tag), 'size': 100, 'sha256': 'b' * 64, 'url': f'{BASE}/{tag}/{image("mdb", tag)}'}]
    if zstd:
        assets.append({'name': f'librescoot-{tag}.ota-zstd.json', 'size': 10, 'sha256': 'c' * 64,
                       'url': f'{BASE}/{tag}/librescoot-{tag}.ota-zstd.json'})
    return {'tag_name': tag, 'published_at': published, 'prerelease': True, 'assets': assets}


class CapabilityAnchorTest(unittest.TestCase):
    def setUp(self):
        self.sidecar = json.dumps(metadata(TAG)).encode()
        self.release = github_release(TAG, sidecar=self.sidecar)
        self.fetch = lambda url: self.sidecar
        self.indexes = {
            'stable': [entry('v1.4.3', '2026-11-19T00:00:00Z')],
            'testing': [entry('testing-20261119T163323', '2026-11-19T16:40:00Z')],
            'nightly': [entry('nightly-20261202T130816', '2026-12-02T13:19:24Z', zstd=True),
                        entry('nightly-20261202T112441', '2026-12-02T11:36:21Z', zstd=True)],
        }

    def anchor(self):
        return anchors.validate_anchor('nightly', self.release, TAG, {}, self.fetch)

    def test_anchor_outside_window_is_retained_annotated_and_sorted(self):
        feeds = anchors.apply(self.indexes, {'nightly': self.anchor()})
        self.assertEqual([r['tag_name'] for r in feeds['nightly']],
                         ['nightly-20261202T130816', TAG, 'nightly-20261202T112441'])
        retained = feeds['nightly'][1]
        for board in ('mdb', 'dbc'):
            policy = next(a for a in retained['assets'] if a['name'] == image(board, TAG))['ota']
            self.assertEqual((policy['kind'], policy['payload_compression']), ('full', 'gzip'))

    def test_anchor_inside_window_is_replaced_not_duplicated(self):
        self.indexes['nightly'].insert(1, entry(TAG, '2026-12-02T12:54:34Z'))
        feeds = anchors.apply(self.indexes, {'nightly': self.anchor()})
        tags = [r['tag_name'] for r in feeds['nightly']]
        self.assertEqual(tags.count(TAG), 1)
        self.assertEqual(feeds['nightly'][1]['assets'][0]['sha256'], 'a' * 64)

    def test_anchor_older_than_retained_bridge_keeps_order(self):
        bridge = entry('nightly-20261120T042503', '2026-11-20T04:30:00Z')
        self.indexes['nightly'] = [entry('nightly-20270201T000000', '2027-02-01T00:00:00Z', zstd=True), bridge]
        feeds = anchors.apply(self.indexes, {'nightly': self.anchor()})
        self.assertEqual([r['tag_name'] for r in feeds['nightly']],
                         ['nightly-20270201T000000', TAG, 'nightly-20261120T042503'])

    def test_zstd_channel_without_anchor_fails_per_channel(self):
        with self.assertRaisesRegex(ValueError, 'nightly: .*OTA_NIGHTLY_CAPABILITY_TAG'):
            anchors.apply(self.indexes, {})
        self.indexes['testing'].insert(0, entry('testing-20261210T100000', '2026-12-10T10:00:00Z', zstd=True))
        with self.assertRaisesRegex(ValueError, 'testing: .*OTA_TESTING_CAPABILITY_TAG'):
            anchors.apply(self.indexes, {'nightly': self.anchor()})

    def test_gzip_only_channels_need_no_anchor(self):
        self.indexes['nightly'] = [entry('nightly-20261202T124610', '2026-12-02T12:54:34Z')]
        self.assertEqual(anchors.apply(self.indexes, {}), self.indexes)

    def test_refuses_ineligible_anchors(self):
        cases = {}
        x = copy.deepcopy(self.release); x['draft'] = True; cases['draft'] = (x, TAG)
        x = copy.deepcopy(self.release); x['prerelease'] = False; cases['not prerelease'] = (x, TAG)
        x = copy.deepcopy(self.release); x['tag_name'] = 'testing-20261202T124610'; cases['wrong channel'] = (x, 'testing-20261202T124610')
        x = copy.deepcopy(self.release); x['assets'].pop(0); cases['missing mdb'] = (x, TAG)
        x = copy.deepcopy(self.release); x['assets'][1]['digest'] = None; cases['no digest'] = (x, TAG)
        x = copy.deepcopy(self.release)
        x['assets'].append({'name': f'librescoot-{TAG}.ota-zstd.json', 'size': 1, 'digest': 'sha256:' + 'c' * 64,
                            'browser_download_url': f'{BASE}/{TAG}/librescoot-{TAG}.ota-zstd.json'})
        cases['zstd marker'] = (x, TAG)
        cases['no metadata'] = (github_release(TAG), TAG)
        for label, (release, tag) in cases.items():
            with self.subTest(label), self.assertRaises(ValueError):
                anchors.validate_anchor('nightly', release, tag, {}, self.fetch)
        with self.assertRaises(ValueError):
            anchors.validate_anchor('nightly', self.release, 'nightly-20261202T130816', {}, self.fetch)

    def test_refuses_anchor_needing_zstd(self):
        zstd = json.dumps(metadata(TAG, 'zstd')).encode()
        with self.assertRaisesRegex(ValueError, 'not installable without payload.zstd'):
            anchors.validate_anchor('nightly', github_release(TAG, sidecar=zstd), TAG, {}, lambda _: zstd)
        doc = metadata(TAG)
        doc['assets'][image('dbc', TAG)]['ota']['requires'].append('payload.zstd')
        body = json.dumps(doc).encode()
        with self.assertRaisesRegex(ValueError, 'not installable without payload.zstd'):
            anchors.validate_anchor('nightly', github_release(TAG, sidecar=body), TAG, {}, lambda _: body)

    def test_stable_anchor_must_be_published_stable(self):
        tag = 'v1.5.0'
        entry_ = anchors.validate_anchor('stable', github_release(tag), tag, {tag: metadata(tag)})
        self.assertEqual(entry_['tag_name'], tag)
        release = github_release(tag); release['prerelease'] = True
        with self.assertRaises(ValueError):
            anchors.validate_anchor('stable', release, tag, {tag: metadata(tag)})


class CapabilityAnchorCliTest(unittest.TestCase):
    def run_cli(self, root, tags, bridge=True):
        v2 = root / 'v2'
        v2.mkdir()
        feeds = {'stable': [entry('v1.4.3', '2026-11-19T00:00:00Z')],
                 'testing': [entry('testing-20261119T163323', '2026-11-19T16:40:00Z')],
                 'nightly': [entry('nightly-20261202T130816', '2026-12-02T13:19:24Z', zstd=True)]}
        for channel, releases in feeds.items():
            (v2 / f'{channel}.json').write_text(json.dumps(releases))
        self.bridges = {'version': 1, 'bridges': {c: {'tag_name': t} for c, t in tags.get('bridges', {}).items()}}
        if bridge:
            (v2 / 'bridge.json').write_text(json.dumps(self.bridges))
        (root / 'anchor-nightly.json').write_text(json.dumps(github_release(TAG)))
        (root / 'backfill.json').write_text(json.dumps({TAG: metadata(TAG)}))
        result = subprocess.run(['python3', str(path), str(v2), str(root), str(root / 'backfill.json'),
                                 tags.get('stable', ''), tags.get('testing', ''), tags.get('nightly', '')],
                                capture_output=True, text=True)
        return v2, feeds, result

    def test_records_anchors_beside_unchanged_bridges(self):
        with tempfile.TemporaryDirectory() as root:
            pins = {'stable': 'v1.4.3', 'testing': 'testing-20261119T163323', 'nightly': 'nightly-20261120T042503'}
            v2, _, result = self.run_cli(Path(root), {'nightly': TAG, 'bridges': pins})
            self.assertEqual(result.returncode, 0, result.stderr)
            manifest = json.loads((v2 / 'bridge.json').read_text())
            self.assertEqual({k: manifest[k] for k in ('version', 'bridges')}, self.bridges)
            self.assertEqual(list(manifest['capability_anchors']), ['nightly'])
            self.assertEqual(manifest['capability_anchors']['nightly']['tag_name'], TAG)
            nightly = json.loads((v2 / 'nightly.json').read_text())
            self.assertEqual([r['tag_name'] for r in nightly], ['nightly-20261202T130816', TAG])
            self.assertEqual(nightly[1], manifest['capability_anchors']['nightly'])

    def test_missing_anchor_fails_without_writing(self):
        with tempfile.TemporaryDirectory() as root:
            v2, feeds, result = self.run_cli(Path(root), {})
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('OTA_NIGHTLY_CAPABILITY_TAG', result.stderr)
            self.assertEqual(json.loads((v2 / 'nightly.json').read_text()), feeds['nightly'])
            self.assertEqual(json.loads((v2 / 'bridge.json').read_text()), self.bridges)

    def test_anchor_requires_bridge_manifest(self):
        with tempfile.TemporaryDirectory() as root:
            v2, _, result = self.run_cli(Path(root), {'nightly': TAG}, bridge=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('bridge pin', result.stderr)
            self.assertFalse((v2 / 'bridge.json').exists())

    def test_anchor_requires_its_channel_bridge(self):
        with tempfile.TemporaryDirectory() as root:
            pins = {'stable': 'v1.4.3', 'testing': 'testing-20261119T163323'}
            v2, feeds, result = self.run_cli(Path(root), {'nightly': TAG, 'bridges': pins})
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("nightly: capability anchor requires the channel's bridge pin", result.stderr)
            self.assertEqual(json.loads((v2 / 'nightly.json').read_text()), feeds['nightly'])


if __name__ == '__main__':
    unittest.main()
