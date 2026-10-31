// Which Wi-Fi the gateway joins, and what it can hear. The password box is emptied as soon as it has been sent.
const $ = (id) => document.getElementById(id);
const SHOWN_UNNAMED = 3;
const JOIN_WAIT_MS = 45000;   // about 30 s for a good password: a 5 s pause, a scan and the handshake
const JOIN_LOOK_MS = 3000;
const JOIN_LEFT_MS = 20000;   // until then the gateway may still be on the network it is leaving
const ROLES = {radar: 'Radar', light: 'Light'};

const strength = (signal) => (signal >= -60 ? 'Strong' : signal >= -75 ? 'Fair' : 'Weak');

export class WifiPanel {
  constructor(source) {
    this.source = source;
    $('wifi-form').addEventListener('submit', (event) => {
      event.preventDefault();
      this.add();
    });
    $('nearby-look').addEventListener('click', () => this.look());
  }

  note(text) {
    $('wifi-note').textContent = text;
  }

  available() {
    const gateway = this.source();
    const usable = gateway && gateway.kind !== 'replay';
    $('wifi-panel').hidden = $('nearby-panel').hidden = !usable;
    return usable ? gateway.id : null;
  }

  // Also runs on a change of source: what one gateway heard must not stand under another.
  async load() {
    this.watch = null;
    $('nearby-lists').hidden = true;
    $('nearby-note').textContent = '';
    const id = this.available();
    if (id) await this.step(fetch(`/api/wifi/${encodeURIComponent(id)}`));
  }

  send(path, body) {
    const id = this.available();
    return fetch(`/api/wifi/${encodeURIComponent(id)}${path}`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  }

  // Returns true when the gateway did what was asked.
  async step(request) {
    try {
      const response = await request;
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        this.note(body?.detail ?? 'The gateway did not answer. Try again.');
        return false;
      }
      this.show(body);
      return true;
    } catch {
      this.note('S²I Hub is not responding. Try again in a moment.');
      return false;
    }
  }

  show({plugged_in: pluggedIn, networks}) {
    $('wifi-add').disabled = !pluggedIn;
    this.note(pluggedIn ? '' : 'The gateway is not plugged into this computer by USB.');
    $('wifi-list').replaceChildren(...networks.map((network) => this.row(network, networks.length)));
  }

  row(network, count) {
    const item = document.createElement('li');
    item.append(Object.assign(document.createElement('b'), {textContent: network.ssid}));
    const standing = network.connected ? 'Connected now' : network.first ? 'Joins this one' : '';
    if (standing) item.append(Object.assign(document.createElement('span'), {textContent: standing}));
    if (!network.first) item.append(this.action('Use', () => this.use(network.ssid)));
    if (count > 1) item.append(this.action('Forget', () => this.forget(network.ssid), 'quiet'));
    return item;
  }

  action(label, run, style = '') {
    const button = Object.assign(document.createElement('button'), {type: 'button', className: `button ${style}`, textContent: label});
    button.addEventListener('click', run);
    return button;
  }

  // The gateway stays quiet about a wrong password, so ask it over USB until it has joined or the wait is over.
  async moved(ssid) {
    const watch = this.watch = {};
    const id = this.available();
    this.note(`The gateway is moving to ${ssid}...`);
    const start = Date.now();
    while (Date.now() - start < JOIN_WAIT_MS) {
      await new Promise((done) => { setTimeout(done, JOIN_LOOK_MS); });
      if (watch !== this.watch) return;
      const body = await fetch(`/api/wifi/${encodeURIComponent(id)}`).then((response) => (response.ok ? response.json() : null)).catch(() => null);
      if (watch !== this.watch) return;
      const on = body?.networks.find((network) => network.connected);
      if (on?.ssid === ssid) {
        this.show(body);
        this.note(`The gateway is on ${ssid}. Put this computer on ${ssid} too, and it will appear here in about a minute.`);
        return;
      }
      if (on && Date.now() - start > JOIN_LEFT_MS) {
        this.show(body);
        this.note(`The gateway could not join ${ssid} and went back to ${on.ssid}. Check the password, and that ${ssid} is switched on and nearby.`);
        return;
      }
    }
    this.note(`The gateway has not joined ${ssid}. Check the password, and that the network is switched on and nearby.`);
    this.load();
  }

  // Null when it could not ask, having said why.
  async hear(path) {
    try {
      const response = await fetch(`/api/${path}/${encodeURIComponent(this.available())}/scan`, {method: 'POST'});
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        $('nearby-note').textContent = body?.detail ?? 'The gateway did not answer. Try again.';
        return null;
      }
      if (body.plugged_in) return body;
      $('nearby-note').textContent = 'The gateway is not plugged into this computer by USB.';
    } catch {
      $('nearby-note').textContent = 'S²I Hub is not responding. Try again in a moment.';
    }
    return null;
  }

  async look() {
    const id = this.available();
    if (!id) return;
    $('nearby-look').disabled = true;
    $('nearby-wifi').replaceChildren();
    $('nearby-bluetooth').replaceChildren();
    $('nearby-note').textContent = 'Listening for Wi-Fi...';
    const wifi = await this.hear('wifi');
    if (wifi && this.available() === id) {
      $('nearby-lists').hidden = false;
      this.heardWifi(wifi.networks);
      $('nearby-note').textContent = 'Listening for Bluetooth...';
      const bluetooth = await this.hear('bluetooth');
      if (bluetooth && this.available() === id) {
        this.heardBluetooth(bluetooth);
        $('nearby-note').textContent = '';
      }
    }
    $('nearby-look').disabled = false;
  }

  heard(name, detail, action, title = '') {
    const item = Object.assign(document.createElement('li'), {title});
    item.append(Object.assign(document.createElement('b'), {textContent: name}));
    item.append(Object.assign(document.createElement('span'), {textContent: detail}));
    if (action) item.append(action);
    return item;
  }

  heardWifi(networks) {
    if (!networks.length) {
      $('nearby-wifi').replaceChildren(this.heard('Nothing heard', 'Try again, or move the gateway.'));
      return;
    }
    $('nearby-wifi').replaceChildren(...networks.map((network) => {
      const bands = network.bands.map((band) => `${band} GHz`).join(', ');
      const detail = [strength(network.signal), bands, network.open ? 'No password' : '', network.blocked ?? ''].filter(Boolean).join(' · ');
      return this.heard(network.ssid, detail, network.blocked ? null : this.action('Choose', () => this.choose(network)), `${network.signal} dBm`);
    }));
  }

  heardBluetooth({supported, links, heard}) {
    if (!supported) {
      $('nearby-bluetooth').replaceChildren(this.heard('Needs newer software', 'Gateway software 0.2.5 or later lists Bluetooth.'));
      return;
    }
    const named = heard.filter((device) => device.name);
    const unnamed = heard.filter((device) => !device.name);
    const rows = [
      ...links.map((link) => this.heard(ROLES[link.role] ?? link.role, 'Connected to the gateway', null, link.address)),
      ...named.map((device) => this.heard(device.name, strength(device.signal), null, `${device.address}, ${device.signal} dBm`)),
      ...unnamed.slice(0, SHOWN_UNNAMED).map((device) => this.heard('Device with no name', strength(device.signal), null, `${device.address}, ${device.signal} dBm`)),
    ];
    if (unnamed.length > SHOWN_UNNAMED) rows.push(this.heard(`${unnamed.length - SHOWN_UNNAMED} more with no name`, 'Further away'));
    $('nearby-bluetooth').replaceChildren(...(rows.length ? rows : [this.heard('Nothing heard', 'Nothing nearby is advertising.')]));
  }

  choose(network) {
    $('wifi-ssid').value = network.ssid;
    $('wifi-password').value = '';
    this.note(network.open ? `${network.ssid} has no password. Press Add and use.` : `Type the password for ${network.ssid}, then press Add and use.`);
    const next = network.open ? $('wifi-add') : $('wifi-password');
    next.scrollIntoView({block: 'center'});
    next.focus();
  }

  async add() {
    this.watch = null;
    const ssid = $('wifi-ssid').value;
    const password = $('wifi-password').value;
    $('wifi-password').value = '';
    this.note('Telling the gateway...');
    if (await this.step(this.send('', {ssid, password}))) {
      $('wifi-ssid').value = '';
      this.moved(ssid);
    }
  }

  async use(ssid) {
    this.watch = null;
    this.note('Telling the gateway...');
    if (await this.step(this.send('/use', {ssid}))) this.moved(ssid);
  }

  async forget(ssid) {
    this.watch = null;
    if (await this.step(this.send('/forget', {ssid}))) this.note(`The gateway has forgotten ${ssid}.`);
  }
}
