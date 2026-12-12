'use strict';

// Version handling for the update check. Pure functions (no Electron), so they are unit-tested.
// Releases live in the ai-hub repository as GitHub Releases tagged twin-wave-previz-v<version>,
// because the repository holds other tools too.

const REPO = 'spencerhinklebiz/ai-hub';
const TAG_PREFIX = 'twin-wave-previz-v';

// '0.2.0', 'v0.2.0', 'twin-wave-previz-v0.2.0', '0.3.0-beta.1' → { nums: [0,3,0], pre: 'beta.1' } or null
function parseVersion(v) {
  if (typeof v !== 'string') return null;
  const m = v.trim().replace(TAG_PREFIX, '').replace(/^v/, '').match(/^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?$/);
  if (!m) return null;
  return { nums: [+m[1], +m[2], +m[3]], pre: m[4] || '' };
}

// <0 if a is older than b, 0 if the same, >0 if newer. A release is newer than its own pre-release.
function compareVersions(a, b) {
  const pa = parseVersion(a), pb = parseVersion(b);
  if (!pa || !pb) throw new Error(`Not a version: ${!pa ? a : b}`);
  for (let i = 0; i < 3; i++) if (pa.nums[i] !== pb.nums[i]) return pa.nums[i] - pb.nums[i];
  if (pa.pre === pb.pre) return 0;
  if (!pa.pre) return 1;
  if (!pb.pre) return -1;
  return pa.pre < pb.pre ? -1 : 1;
}

// From GitHub's release list, the newest published (non-draft, non-pre-release) Twin Wave Previz
// release that is newer than `current` and has a Mac installer for `arch`; otherwise null.
function newestRelease(releases, current, arch = 'arm64') {
  let best = null;
  for (const r of releases || []) {
    if (!r || r.draft || r.prerelease || typeof r.tag_name !== 'string' || !r.tag_name.startsWith(TAG_PREFIX)) continue;
    const version = r.tag_name.slice(TAG_PREFIX.length);
    if (!parseVersion(version) || compareVersions(version, current) <= 0) continue;
    const asset = (r.assets || []).find((a) => a.name.endsWith('.dmg') && a.name.includes(arch));
    if (!asset) continue;
    if (best && compareVersions(version, best.version) <= 0) continue;
    best = {
      version,
      tag: r.tag_name,
      notes: (r.body || '').trim(),
      page: r.html_url,
      asset: { name: asset.name, url: asset.browser_download_url, size: asset.size, digest: asset.digest || null },
    };
  }
  return best;
}

module.exports = { REPO, TAG_PREFIX, parseVersion, compareVersions, newestRelease };
