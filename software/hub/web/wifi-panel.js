// Which Wi-Fi the gateway joins. The password box is emptied as soon as it has been sent.
const $ = (id) => document.getElementById(id);

export class WifiPanel {
  constructor(source) {
    this.source = source;
    $('wifi-form').addEventListener('submit', (event) => {
      event.preventDefault();
      this.add();
    });
  }

  note(text) {
    $('wifi-note').textContent = text;
  }

  available() {
    const gateway = this.source();
    const usable = gateway && gateway.kind !== 'replay';
    $('wifi-panel').hidden = !usable;
    return usable ? gateway.id : null;
  }

  async load() {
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
    if (network.first) item.append(Object.assign(document.createElement('span'), {textContent: 'Joins this one'}));
    else item.append(this.action('Use', () => this.use(network.ssid)));
    if (count > 1) item.append(this.action('Forget', () => this.forget(network.ssid), 'quiet'));
    return item;
  }

  action(label, run, style = '') {
    const button = Object.assign(document.createElement('button'), {type: 'button', className: `button ${style}`, textContent: label});
    button.addEventListener('click', run);
    return button;
  }

  moved(ssid) {
    this.note(`The gateway is moving to ${ssid}. Put this computer on ${ssid} too, and it will reappear here in about a minute.`);
  }

  async add() {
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
    this.note('Telling the gateway...');
    if (await this.step(this.send('/use', {ssid}))) this.moved(ssid);
  }

  async forget(ssid) {
    if (await this.step(this.send('/forget', {ssid}))) this.note(`The gateway has forgotten ${ssid}.`);
  }
}
