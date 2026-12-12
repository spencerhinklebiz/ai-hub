'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { parseVersion, compareVersions, newestRelease, TAG_PREFIX } = require('../main/version');
const pkg = require('../package.json');

test('parses plain, v-prefixed, tagged and pre-release versions', () => {
  assert.deepStrictEqual(parseVersion('0.2.0'), { nums: [0, 2, 0], pre: '' });
  assert.deepStrictEqual(parseVersion('v1.10.3'), { nums: [1, 10, 3], pre: '' });
  assert.deepStrictEqual(parseVersion(`${TAG_PREFIX}0.3.0-beta.1`), { nums: [0, 3, 0], pre: 'beta.1' });
  assert.strictEqual(parseVersion('latest'), null);
  assert.strictEqual(parseVersion('1.2'), null);
});

test('compares numerically, and a release beats its pre-release', () => {
  assert.ok(compareVersions('0.10.0', '0.9.9') > 0);
  assert.ok(compareVersions('1.0.0', '1.0.0-rc.1') > 0);
  assert.ok(compareVersions('1.0.0-rc.1', '1.0.0') < 0);
  assert.strictEqual(compareVersions('v0.2.0', '0.2.0'), 0);
  assert.throws(() => compareVersions('x', '1.0.0'));
});

const rel = (tag, extra = {}) => ({
  tag_name: tag, draft: false, prerelease: false, body: `notes ${tag}`, html_url: `https://github.com/x/releases/${tag}`,
  assets: [{ name: `Twin-Wave-Previz-${tag.replace(TAG_PREFIX, '')}-arm64.dmg`, browser_download_url: `https://dl/${tag}.dmg`, size: 100, digest: 'sha256:ab' }],
  ...extra,
});

test('picks the newest newer release with a Mac installer, ignoring other tools, drafts and pre-releases', () => {
  const list = [
    rel('lyric-visualizer-v9.0.0'),
    rel(`${TAG_PREFIX}0.4.0`, { draft: true }),
    rel(`${TAG_PREFIX}0.3.5`, { prerelease: true }),
    rel(`${TAG_PREFIX}0.3.0`),
    rel(`${TAG_PREFIX}0.3.1`, { assets: [] }),
    rel(`${TAG_PREFIX}0.2.1`),
    rel(`${TAG_PREFIX}0.1.0`),
  ];
  const best = newestRelease(list, '0.2.0', 'arm64');
  assert.strictEqual(best.version, '0.3.0');
  assert.strictEqual(best.asset.url, `https://dl/${TAG_PREFIX}0.3.0.dmg`);
  assert.strictEqual(best.asset.digest, 'sha256:ab');
  assert.strictEqual(newestRelease(list, '0.3.0', 'arm64'), null);
  assert.strictEqual(newestRelease(list, '0.2.0', 'x64'), null);
  assert.strictEqual(newestRelease([], '0.2.0'), null);
});

test('package version is a valid version', () => {
  assert.ok(parseVersion(pkg.version));
});
