'use strict';

// Check for updates.
//  - Installed app: looks at the GitHub Releases of the (public) ai-hub repository, downloads the
//    newer Mac installer to Downloads, checks it, and opens it so it can be dragged into
//    Applications. The app is not code-signed, so macOS cannot let it replace itself silently.
//  - Running from source (npm start in a git checkout): fetches the branch, pulls the new
//    commits, runs npm install if the dependencies changed, and restarts.
// No key or password is needed: the repository is public.

const { app, dialog, shell, net } = require('electron');
const { execFile } = require('child_process');
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const { REPO, newestRelease } = require('./version');

const ROOT = path.join(__dirname, '..');

function run(cmd, args, opts = {}) {
  return new Promise((resolve, reject) => {
    execFile(cmd, args, { cwd: ROOT, timeout: opts.timeout || 60000, maxBuffer: 8 << 20 }, (err, stdout, stderr) => {
      if (err) reject(new Error((stderr || err.message).trim().split('\n').slice(-3).join(' ')));
      else resolve(stdout.trim());
    });
  });
}

class Updater {
  constructor(getWin, notify) {
    this.getWin = getWin;
    this.notify = notify; // sends the latest status to the window
    this.busy = false;
    this.last = null;
  }

  isSourceCheckout() {
    return !app.isPackaged && fs.existsSync(path.join(ROOT, '..', '.git'));
  }

  async check({ interactive = false } = {}) {
    if (this.busy) return this.last;
    this.busy = true;
    let status;
    try {
      status = this.isSourceCheckout() ? await this.checkSource() : await this.checkRelease();
    } catch (e) {
      status = { mode: this.isSourceCheckout() ? 'source' : 'release', available: false, error: e.message };
    } finally {
      this.busy = false;
    }
    status.checkedAt = new Date().toISOString();
    status.current = app.getVersion();
    this.last = status;
    this.notify(status);
    if (interactive) await this.prompt(status);
    return status;
  }

  // ---------- installed app: GitHub Releases ----------
  async checkRelease() {
    const res = await net.fetch(`https://api.github.com/repos/${REPO}/releases?per_page=50`, {
      headers: { Accept: 'application/vnd.github+json', 'User-Agent': 'Twin-Wave-Previz-updater' },
      signal: AbortSignal.timeout(15000),
    });
    if (!res.ok) throw new Error(`GitHub answered ${res.status}${res.status === 403 ? ' (too many checks; try again in an hour)' : ''}`);
    const best = newestRelease(await res.json(), app.getVersion(), process.arch === 'arm64' ? 'arm64' : 'x64');
    return best ? { mode: 'release', available: true, ...best } : { mode: 'release', available: false };
  }

  async downloadRelease(s) {
    const win = this.getWin();
    const file = path.join(app.getPath('downloads'), path.basename(s.asset.name));
    const res = await net.fetch(s.asset.url, { headers: { 'User-Agent': 'Twin-Wave-Previz-updater' } });
    if (!res.ok || !res.body) throw new Error(`Download failed (${res.status}).`);
    const total = s.asset.size || +res.headers.get('content-length') || 0;
    const hash = crypto.createHash('sha256');
    const out = fs.createWriteStream(file);
    let got = 0;
    const reader = res.body.getReader();
    try {
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        got += value.length;
        hash.update(value);
        if (!out.write(Buffer.from(value))) await new Promise((r) => out.once('drain', r));
        if (win && total) win.setProgressBar(got / total);
      }
    } finally {
      await new Promise((r) => out.end(r));
      if (win) win.setProgressBar(-1);
    }
    if (total && got !== total) throw new Error(`Download was cut short (${got} of ${total} bytes).`);
    if (s.asset.digest && s.asset.digest.startsWith('sha256:') && `sha256:${hash.digest('hex')}` !== s.asset.digest) {
      fs.rmSync(file, { force: true });
      throw new Error('The downloaded installer did not match its checksum, so it was deleted. Try again.');
    }
    return file;
  }

  // ---------- running from source: the git branch ----------
  async checkSource() {
    const branch = await run('git', ['rev-parse', '--abbrev-ref', 'HEAD']);
    let upstream;
    try { upstream = await run('git', ['rev-parse', '--abbrev-ref', '--symbolic-full-name', '@{u}']); }
    catch { throw new Error(`The branch ${branch} has no upstream on GitHub, so there is nothing to compare with.`); }
    const remote = upstream.split('/')[0];
    await run('git', ['fetch', '--quiet', remote], { timeout: 60000 });
    // only commits that touch this app count
    const behind = +(await run('git', ['rev-list', '--count', `HEAD..${upstream}`, '--', '.']));
    const changes = behind ? (await run('git', ['log', '--format=%s', '-n', '15', `HEAD..${upstream}`, '--', '.'])).split('\n').filter(Boolean) : [];
    const dirty = (await run('git', ['status', '--porcelain', '--', '.'])).split('\n').filter(Boolean).length;
    return { mode: 'source', available: behind > 0, branch, upstream, behind, changes, dirty };
  }

  async applySource(s) {
    if (s.dirty) throw new Error(`${s.dirty} file${s.dirty > 1 ? 's have' : ' has'} local changes in twin-wave-previz. Commit or discard them first (git status shows which).`);
    const before = await run('git', ['rev-parse', 'HEAD']);
    await run('git', ['pull', '--ff-only'], { timeout: 120000 });
    const after = await run('git', ['rev-parse', 'HEAD']);
    const changed = await run('git', ['diff', '--name-only', before, after, '--', 'package.json', 'package-lock.json']);
    if (changed) {
      try { await run(process.platform === 'win32' ? 'npm.cmd' : 'npm', ['install'], { timeout: 600000 }); }
      catch (e) { return { restart: false, note: `The code is updated but npm install failed: ${e.message}. Run npm install in Terminal in the twin-wave-previz folder, then npm start.` }; }
    }
    return { restart: true };
  }

  // ---------- dialogs ----------
  async prompt(s) {
    const win = this.getWin();
    const box = (opts) => dialog.showMessageBox(win, { title: 'Check for Updates', ...opts });
    if (s.error) {
      await box({ type: 'warning', message: 'Could not check for updates.', detail: s.error });
      return;
    }
    if (!s.available) {
      await box({ type: 'info', message: 'Twin Wave Previz is up to date.', detail: s.mode === 'source' ? `Version ${app.getVersion()}, running from source on ${s.branch}.` : `Version ${app.getVersion()}.` });
      return;
    }
    try {
      if (s.mode === 'source') {
        const list = s.changes.map((c) => `• ${c}`).join('\n');
        const { response } = await box({
          type: 'info', buttons: ['Update and Restart', 'Later'], defaultId: 0, cancelId: 1,
          message: `${s.behind} new change${s.behind > 1 ? 's' : ''} on ${s.branch}.`,
          detail: `${list}${s.dirty ? `\n\nThis copy has local changes in ${s.dirty} file${s.dirty > 1 ? 's' : ''}; the update will not overwrite them, so it will stop.` : ''}`,
        });
        if (response !== 0) return;
        const r = await this.applySource(s);
        if (!r.restart) { await box({ type: 'warning', message: 'Update needs one more step.', detail: r.note }); return; }
        app.relaunch();
        app.exit(0);
      } else {
        const { response } = await box({
          type: 'info', buttons: ['Download', 'Release Page', 'Later'], defaultId: 0, cancelId: 2,
          message: `Twin Wave Previz ${s.version} is available. You have ${app.getVersion()}.`,
          detail: (s.notes || 'No release notes.').slice(0, 1500),
        });
        if (response === 1) { shell.openExternal(s.page); return; }
        if (response !== 0) return;
        const file = await this.downloadRelease(s);
        const err = await shell.openPath(file);
        if (err) throw new Error(`Downloaded to ${file} but could not open it: ${err}`);
        const { response: q } = await box({
          type: 'info', buttons: ['Quit Now', 'Later'], defaultId: 0, cancelId: 1,
          message: 'The installer is open.',
          detail: 'Quit Twin Wave Previz, then drag it onto Applications in the installer window and choose Replace. Your patch, fixture types and settings are kept.\n\nThe first time you open the new version, right-click it and choose Open (the app is not signed by Apple yet).',
        });
        if (q === 0) app.quit();
      }
    } catch (e) {
      await box({ type: 'warning', message: 'The update did not finish.', detail: e.message });
    }
  }
}

module.exports = { Updater };
