// Connection to the desktop bridge (NDI out, Resolume plugin, OSC). Optional: the app runs without it.

export class BridgeLink {
  constructor({ role = 'control', onCommand = () => {}, onMessage = () => {}, onStatus = () => {} } = {}) {
    this.role = role;
    this.onCommand = onCommand;
    this.onMessage = onMessage;
    this.onStatus = onStatus;
    this.ws = null;
    this.url = '';
    this.wanted = false;
    this.retry = 500;
    this.state = 'off';
    this.last = {}; // last message of each kind, resent on reconnect
  }
  static defaultUrl() {
    const l = globalThis.location;
    if (!l || !/^https?:$/.test(l.protocol)) return '';
    return `${l.protocol === 'https:' ? 'wss' : 'ws'}://${l.host}/ws`;
  }
  connect(url) {
    this.url = url;
    this.wanted = !!url;
    this.close(true);
    if (this.wanted) this.open();
  }
  open() {
    let ws;
    try { ws = new WebSocket(this.url); } catch (e) { this.setState('error', String(e.message || e)); return; }
    this.ws = ws;
    this.setState('connecting');
    ws.onopen = () => {
      this.retry = 500;
      this.setState('on');
      ws.send(JSON.stringify({ type: 'hello', role: this.role }));
      for (const k of ['style', 'card', 'word']) if (this.last[k]) ws.send(JSON.stringify(this.last[k]));
    };
    ws.onmessage = (ev) => {
      let m;
      try { m = JSON.parse(ev.data); } catch { return; }
      if (m.type === 'command') this.onCommand(m);
      else this.onMessage(m);
    };
    ws.onclose = () => {
      if (this.ws !== ws) return;
      this.ws = null;
      this.setState(this.wanted ? 'connecting' : 'off');
      if (this.wanted) setTimeout(() => this.wanted && !this.ws && this.open(), (this.retry = Math.min(this.retry * 2, 8000)));
    };
    ws.onerror = () => {};
  }
  close(keepWanted = false) {
    if (!keepWanted) this.wanted = false;
    const ws = this.ws;
    this.ws = null;
    if (ws) ws.close();
    if (!keepWanted) this.setState('off');
  }
  setState(s, detail = '') { this.state = s; this.onStatus(s, detail); }
  send(msg) {
    if (['style', 'card', 'word'].includes(msg.type)) this.last[msg.type] = msg;
    if (msg.type === 'clear') { this.last.card = null; this.last.word = null; }
    if (this.ws && this.ws.readyState === 1) this.ws.send(JSON.stringify(msg));
  }
}
