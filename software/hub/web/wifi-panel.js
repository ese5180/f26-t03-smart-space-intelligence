// Which Wi-Fi the gateway joins, chosen from what it can hear, and what Bluetooth it can hear. The password box is emptied
// as soon as it has been sent.
const $ = (id) => document.getElementById(id);
const SHOWN_UNNAMED = 3;
const JOIN_WAIT_MS = 90000;   // a good password takes about 30 s, and a phone's hotspot can take longer to answer
const JOIN_LOOK_MS = 3000;
const JOIN_LEFT_MS = 20000;   // until then the gateway may still be on the network it is leaving
const FOLLOW_WAIT_MS = 180000; // long enough to move this computer too
const ROLES = {radar: 'Radar', light: 'Light'};

const strength = (signal) => (signal >= -60 ? 'Strong' : signal >= -75 ? 'Fair' : 'Weak');
const level = (signal) => (signal >= -60 ? 3 : signal >= -75 ? 2 : 1);
const pause = (ms) => new Promise((done) => { setTimeout(done, ms); });
// the board on USB as an answer says it, and what tells one board from another
const boardOf = (usb) => (usb ? {serial: usb.serial ?? null, jlink: usb.jlink ?? null} : null);
const boardKey = (board) => (board ? board.serial || board.jlink || '' : null);

export class WifiPanel {
  constructor(source) {
    this.source = source;
    this.saved = [];
    this.near = null;        // what the gateway last heard, or null when it has not listened
    this.nearMs = 0;
    this.sourceId = null;
    this.asking = null;      // the network whose password is being asked for
    this.joining = null;     // the network the gateway is moving to
    this.looking = false;
    this.jlink = null;       // the gateway on USB chosen here, when several are plugged in and the room has none yet
    this.choosing = false;   // a gateway on USB has to be chosen before anything is asked of one
    this.epoch = 0;          // one for each room and gateway chosen: an answer asked for under another is let go
    $('wifi-look').addEventListener('click', () => this.listen());
    $('wifi-board').addEventListener('change', () => this.choose($('wifi-board').value));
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
    const id = this.available();
    $('nearby-lists').hidden = true;
    $('nearby-note').textContent = '';
    if (id !== this.sourceId) {
      this.sourceId = id;
      this.epoch += 1;
      this.jlink = null;
      this.choosing = false;
      this.seenBoard = null;
      this.watch = null;
      this.joining = this.asking = this.near = null;
      this.nearMs = 0;
      this.saved = [];
      this.render();
    }
    if (!id || this.joining) return;
    if (!(await this.pickBoard(id))) return;
    await this.step(fetch(`/api/wifi/${encodeURIComponent(id)}${this.query()}`));
    // No listening just for opening Devices: a scan takes the gateway off its channel for seconds while it streams the
    // radar to the Hub (UI review, 11/21). The Look button asks for one.
  }

  // The board chosen, for a read: only that one is opened
  query() {
    return this.jlink ? `?jlink=${encodeURIComponent(this.jlink)}` : '';
  }

  // The gateway on USB this sets up, changed here alone: whatever changes it, a choice or a list that no longer has it,
  // lets go of what was shown, heard and typed for the last one, and of every answer asked for under it. Changed by the
  // list without that, a late list of the board chosen before took the page, and a Forget, back to it (review of P3CC)
  target(jlink) {
    if (jlink === this.jlink) return;
    this.epoch += 1;
    this.jlink = jlink;
    this.watch = null;       // a join being watched was the last one's
    this.joining = null;
    this.seenBoard = null;
    this.saved = [];
    this.near = null;
    this.nearMs = 0;
    this.asking = null;
    this.render();
  }

  // Which gateway on USB this sets up. A room with a gateway of its own finds it by asking each board, and one board
  // alone is the one; with several and the room having none yet, it is chosen here by its J-Link, another room's not
  // offered: unplugging all but one was asked for (the user, 11/26). False while nothing is chosen, and while the list
  // is asked for: nothing is asked of a gateway before it is known which (review of P3CC).
  async pickBoard(id) {
    const epoch = this.epoch;
    this.choosing = true;
    this.render();
    let listed = null;
    try {
      const response = await fetch(`/api/wifi/${encodeURIComponent(id)}/boards`);
      listed = response.ok ? await response.json() : null;
    } catch {
      listed = null;
    }
    if (id !== this.sourceId || epoch !== this.epoch) return false;
    if (!listed) {
      this.note('FallSentry Hub could not say which gateways are plugged in by USB. Open Devices again in a moment.');
      return false;
    }
    const boards = listed.boards ?? [];
    const can = boards.filter((board) => board.can);
    if (listed.own || !boards.length || (boards.length === 1 && can.length === 1)) {
      // the room's own, found by asking each; none plugged in; or one alone that may be set up here, by its J-Link
      this.target(!listed.own && can.length === 1 ? can[0].jlink : null);
      this.choosing = false;
      $('wifi-board-line').hidden = true;
      this.render();
      return true;
    }
    const kept = this.jlink && can.some((board) => board.jlink === this.jlink) ? this.jlink : null;
    this.target(kept ?? (can.length === 1 ? can[0].jlink : null));
    const none = Object.assign(document.createElement('option'), {value: '', textContent: 'Choose a gateway', disabled: true, selected: !this.jlink});
    const options = boards.map((board) => Object.assign(document.createElement('option'), {
      value: board.jlink, disabled: !board.can, selected: board.jlink === this.jlink,
      textContent: `${board.gateway ?? 'A gateway FallSentry has not seen on Wi-Fi yet'} (J-Link ${board.jlink})${board.can ? '' : ", another room's"}`}));
    $('wifi-board').replaceChildren(none, ...options);
    $('wifi-board-line').hidden = false;
    this.choosing = !this.jlink;
    this.render();
    if (this.choosing) {
      this.note(can.length ? 'Several gateways are plugged in by USB. Choose the one to set up.'
        : "The gateway plugged in by USB is another room's. Choose that room above to set it up.");
      return false;
    }
    return true;
  }

  // Another gateway chosen: what was shown and typed was the last one's, and is let go before its own is read
  async choose(jlink) {
    if (!jlink || jlink === this.jlink || this.joining) {
      // the list shows the gateway set up, not one asked for and refused: shown as B while a network was joined on A,
      // a Forget after went to A (review of P3CD)
      $('wifi-board').value = this.jlink ?? '';
      return;
    }
    this.choosing = false;
    this.target(jlink);
    this.note('');
    await this.step(fetch(`/api/wifi/${encodeURIComponent(this.sourceId)}${this.query()}`));
  }

  // a change goes with the board the panel showed, so that it goes to that board or nowhere (review of P3BW); from a
  // row, with the board that row was drawn for (review of P3BZ)
  send(path, body, board = this.seenBoard) {
    const id = this.available();
    const seen = {seen_serial: board?.serial ?? null, seen_jlink: board?.jlink ?? null};
    return fetch(`/api/wifi/${encodeURIComponent(id)}${path}`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({...body, ...seen})});
  }

  // Returns true when the gateway did what was asked. An answer for a source no longer shown is dropped: it filled
  // Practice's list with the real gateway's networks (sixth review, 11/21).
  async step(request) {
    const asked = this.sourceId;
    const epoch = this.epoch;
    try {
      const response = await request;
      const body = await response.json().catch(() => null);
      if (asked !== this.sourceId || epoch !== this.epoch) return false;
      if (!response.ok) {
        this.note(body?.detail ?? 'The gateway did not answer. Try again.');
        return false;
      }
      this.show(body);
      return true;
    } catch {
      this.note('FallSentry Hub is not responding. Try again in a moment.');
      return false;
    }
  }

  show({plugged_in: pluggedIn, networks, computer, usb}) {
    this.pluggedIn = pluggedIn;
    this.saved = networks;
    if (!this.joining) this.note(pluggedIn ? '' : 'The gateway is not plugged into this computer by USB.');
    // Which board is on the cable, by name: the panel acts on that one, whichever gateway is chosen above (11/21)
    const plugged = !pluggedIn || !usb ? '' : !usb.known ? `A gateway FallSentry has not seen on Wi-Fi yet is plugged in by USB${usb.jlink ? ` (J-Link ${usb.jlink})` : ''}. `
      : usb.this ? `${usb.name} is plugged in by USB. ` : `${usb.name} is plugged in by USB, not the gateway chosen above: what you do here goes to ${usb.name}. `;
    if (!pluggedIn || usb !== undefined) this.usb = plugged;
    if (!pluggedIn || usb !== undefined) this.adopt(pluggedIn ? usb : null);
    $('wifi-here').textContent = `${this.usb ?? ''}${computer ? `This computer is on ${computer}.` : ''}`;
    if (this.boardChanged) {
      this.boardChanged = false;
      this.note('Another board is plugged in by USB now, so what was heard before is cleared. Look for networks again.');
    }
    this.render();
  }

  // The board on USB as the Hub read it with this answer. Another one, or none: what was heard and the form being
  // filled were the last board's, and are let go, so that nothing heard on one is written to another; kept, a Join
  // typed for A went to B with B's own name on it (review of P3BY)
  adopt(usb) {
    const board = boardOf(usb);
    if (boardKey(board) !== boardKey(this.seenBoard ?? null) && (this.near !== null || this.asking)) {
      this.near = null;
      this.nearMs = 0;
      this.asking = null;
      this.boardChanged = board !== null;
    }
    this.seenBoard = board;
  }

  // A scan answered by another board than the one shown, the cable moved: that board's saved networks, name and
  // identity are read first, all from one answer, with nothing to change meanwhile. Taken from the scan alone, the
  // last board's list and name stood over the new board's identity, and Forget on that list went to the new board
  // (review of P3BZ). True when what was heard can be shown with it.
  async reread(heardBy) {
    this.seenBoard = null;
    this.saved = [];
    this.near = null;
    this.nearMs = 0;
    this.asking = null;
    this.usb = '';
    $('wifi-here').textContent = '';
    this.note('Another board is plugged in by USB now. Reading what it holds...');
    this.render();
    if (!(await this.step(fetch(`/api/wifi/${encodeURIComponent(this.sourceId)}${this.query()}`))) || !this.pluggedIn) return false;
    if (boardKey(this.seenBoard ?? null) !== boardKey(heardBy)) {
      this.note('Another board is plugged in by USB now. Look for networks again.');
      return false;
    }
    this.note('Another board is plugged in by USB now. These are the networks it holds and hears.');
    return true;
  }

  // Asks the gateway what it can hear. Each list is kept apart from the saved ones until it is shown.
  async listen() {
    const id = this.available();
    if (!id || this.looking || this.joining) return;
    if (this.choosing) {
      this.note('Choose the gateway on USB first.');
      return;
    }
    const epoch = this.epoch;
    this.looking = true;
    this.render();
    try {
      let response = await this.send(`/scan${this.query()}`);
      if (response.status === 409) {   // it can turn away a scan straight after another one
        await pause(JOIN_LOOK_MS);
        if (epoch !== this.epoch || id !== this.available()) return;   // asked again only of the gateway still chosen
        response = await this.send(`/scan${this.query()}`);
      }
      const body = await response.json().catch(() => null);
      if (id !== this.available() || epoch !== this.epoch) return;
      if (!response.ok) {
        this.note(body?.detail ?? 'The gateway did not answer. Try again.');
      } else if (body.plugged_in) {
        const heardBy = boardOf(body.usb ?? null);
        if (boardKey(heardBy) !== boardKey(this.seenBoard ?? null) && !(await this.reread(heardBy))) return;
        this.near = body.networks;
        this.nearMs = Date.now();
      } else {
        this.note('The gateway is not plugged into this computer by USB.');
      }
    } catch {
      this.note('FallSentry Hub is not responding. Try again in a moment.');
    } finally {
      this.looking = false;
      this.render();
    }
  }

  // Those the gateway is on and holds come first, as on a phone, then the rest by signal.
  networks() {
    const near = new Map((this.near ?? []).map((network) => [network.ssid, network]));
    const saved = this.saved.map((network) => ({...near.get(network.ssid), ...network, saved: true, away: this.near !== null && !near.has(network.ssid)}));
    saved.sort((a, b) => Number(b.connected) - Number(a.connected));
    const known = new Set(saved.map((network) => network.ssid));
    return [...saved, ...(this.near ?? []).filter((network) => !known.has(network.ssid)).sort((a, b) => b.signal - a.signal)];
  }

  render() {
    const typed = $('wifi-password')?.value;   // a list arriving must not wipe what is being typed
    const look = $('wifi-look');
    look.disabled = this.looking || Boolean(this.joining) || this.choosing || !this.available();
    $('wifi-board').disabled = Boolean(this.joining);   // not another gateway while one joins a network
    look.textContent = this.looking ? 'Looking...' : this.near ? 'Look again' : 'Look for networks';
    const rows = this.networks().map((network) => this.row(network));
    if (this.looking && !this.near) rows.push(this.waiting());
    $('wifi-list').replaceChildren(...rows);
    const box = $('wifi-password');
    if (box) {
      box.value = typed ?? '';
      box.focus();
    }
  }

  waiting() {
    const item = Object.assign(document.createElement('li'), {className: 'net'});
    item.append(Object.assign(document.createElement('p'), {className: 'net-wait', textContent: 'Looking for networks. This takes about 15 seconds.'}));
    return item;
  }

  status(network) {
    if (network.ssid === this.joining) return 'Joining...';
    if (network.connected) return 'Connected';
    if (network.blocked) return network.blocked;
    if (network.saved) return network.away ? 'Saved, not nearby' : 'Saved';
    return network.open ? 'No password' : '';
  }

  bars(network) {
    const bars = Object.assign(document.createElement('span'), {className: 'net-bars', title: network.signal === undefined ? '' : `${strength(network.signal)}, ${network.signal} dBm`});
    bars.dataset.level = network.signal === undefined ? 0 : level(network.signal);
    bars.append(...[1, 2, 3].map(() => document.createElement('i')));
    return bars;
  }

  row(network) {
    const board = this.seenBoard ?? null;   // what this row shows is this board's, and so is what it changes
    const item = Object.assign(document.createElement('li'), {className: `net${network.connected ? ' on' : ''}`});
    const pick = Object.assign(document.createElement('button'), {type: 'button', className: 'net-pick'});
    pick.disabled = Boolean(this.joining) || network.connected || Boolean(network.blocked);
    pick.addEventListener('click', () => this.pick(network, board));
    const words = document.createElement('span');
    words.className = 'net-words';
    words.append(Object.assign(document.createElement('b'), {textContent: network.ssid}));
    const status = this.status(network);
    if (status) words.append(Object.assign(document.createElement('span'), {textContent: status}));
    pick.append(this.bars(network), words);
    const line = Object.assign(document.createElement('div'), {className: 'net-row'});
    line.append(pick);
    if (network.saved && this.saved.length > 1) {
      const forget = Object.assign(document.createElement('button'), {type: 'button', className: 'button quiet', textContent: 'Forget'});
      forget.disabled = Boolean(this.joining);
      forget.addEventListener('click', () => this.forget(network.ssid, board));
      line.append(forget);
    }
    item.append(line);
    if (network.ssid === this.asking) item.append(this.password(network, board));
    return item;
  }

  password(network, board) {
    const form = Object.assign(document.createElement('form'), {className: 'net-join', autocomplete: 'off'});
    const box = Object.assign(document.createElement('input'), {id: 'wifi-password', type: 'password', maxLength: 64, autocomplete: 'new-password'});
    const field = Object.assign(document.createElement('label'), {className: 'field', textContent: `Password for ${network.ssid}`});
    field.append(box);
    const shown = Object.assign(document.createElement('label'), {className: 'switch'});
    const check = Object.assign(document.createElement('input'), {type: 'checkbox'});
    check.addEventListener('change', () => { box.type = check.checked ? 'text' : 'password'; });
    shown.append(check, 'Show');
    const join = Object.assign(document.createElement('button'), {type: 'submit', className: 'button primary', textContent: 'Join'});
    const cancel = Object.assign(document.createElement('button'), {type: 'button', className: 'button quiet', textContent: 'Cancel'});
    cancel.addEventListener('click', () => {
      this.asking = null;
      this.render();
    });
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      this.join(network.ssid, board);
    });
    form.append(field, shown, join, cancel);
    return form;
  }

  pick(network, board) {
    this.note('');
    if (network.saved) {
      this.asking = null;
      this.use(network.ssid, board);
    } else if (network.open) {
      this.join(network.ssid, board);
    } else {
      this.asking = network.ssid;
      this.render();
    }
  }

  async join(ssid, board) {
    const box = $('wifi-password');
    const password = box ? box.value : '';
    if (box) box.value = '';
    this.watch = null;
    this.note('Telling the gateway...');
    if (await this.step(this.send('', {ssid, password}, board))) {
      this.asking = null;
      this.moved(ssid);
    }
  }

  async use(ssid, board) {
    this.watch = null;
    this.note('Telling the gateway...');
    if (await this.step(this.send('/use', {ssid}, board))) this.moved(ssid);
  }

  async forget(ssid, board) {
    this.watch = null;
    if (await this.step(this.send('/forget', {ssid}, board))) this.note(`The gateway has forgotten ${ssid}.`);
  }

  ask(id) {
    return fetch(`/api/wifi/${encodeURIComponent(id)}${this.query()}`).then((response) => (response.ok ? response.json() : null)).catch(() => null);
  }

  finish(body, words) {
    this.joining = null;
    if (body) this.show(body);
    this.note(words);
    this.render();
  }

  // The gateway stays quiet about a wrong password, so ask it over USB until it has joined or the wait is over.
  async moved(ssid) {
    const watch = this.watch = {};
    const id = this.available();
    this.joining = ssid;
    this.render();
    const start = Date.now();
    while (Date.now() - start < JOIN_WAIT_MS) {
      this.note(`The gateway is moving to ${ssid}. This can take a minute (${Math.round((Date.now() - start) / 1000)} s so far).`);
      await pause(JOIN_LOOK_MS);
      if (watch !== this.watch) return;
      const body = await this.ask(id);
      if (watch !== this.watch) return;
      const on = body?.networks.find((network) => network.connected);
      if (on?.ssid === ssid) {
        this.follow(ssid, id, body, watch);
        return;
      }
      if (on && Date.now() - start > JOIN_LEFT_MS) {
        this.finish(body, `The gateway could not join ${ssid} and went back to ${on.ssid}. Check the password, and that ${ssid} is switched on and nearby.`);
        return;
      }
    }
    const last = await this.ask(id);
    if (watch !== this.watch) return;
    this.finish(last, `The gateway has not joined ${ssid}. Check the password, and that the network is switched on and nearby.`);
  }

  // It has joined. It shows up here once this computer can reach it, so say so until it does.
  async follow(ssid, id, joined, watch) {
    let body = joined;
    const start = Date.now();
    while (Date.now() - start < FOLLOW_WAIT_MS) {
      const together = body?.computer === ssid;
      if (together && this.source()?.connected) {
        this.finish(body, `The gateway and this computer are both on ${ssid}.`);
        return;
      }
      this.finish(body, together ? `The gateway is on ${ssid}. This computer is too, so it will appear here in about a minute.`
        : `The gateway is on ${ssid}. Put this computer on ${ssid} too, and it will appear here in about a minute.`);
      await pause(JOIN_LOOK_MS);
      if (watch !== this.watch) return;
      body = await this.ask(id) ?? body;
      if (watch !== this.watch) return;
    }
  }

  // Null when it could not ask, having said why.
  async hear(path) {
    try {
      const response = await fetch(`/api/${path}/${encodeURIComponent(this.available())}/scan${this.query()}`, {method: 'POST'});
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        $('nearby-note').textContent = body?.detail ?? 'The gateway did not answer. Try again.';
        return null;
      }
      if (body.plugged_in) return body;
      $('nearby-note').textContent = 'The gateway is not plugged into this computer by USB.';
    } catch {
      $('nearby-note').textContent = 'FallSentry Hub is not responding. Try again in a moment.';
    }
    return null;
  }

  async look() {
    const id = this.available();
    if (!id) return;
    if (this.choosing) {
      $('nearby-note').textContent = 'Choose the gateway on USB first, under Gateway Wi-Fi.';
      return;
    }
    const epoch = this.epoch;
    $('nearby-look').disabled = true;
    $('nearby-bluetooth').replaceChildren();
    $('nearby-note').textContent = 'Listening for Bluetooth...';
    const bluetooth = await this.hear('bluetooth');
    if (bluetooth && this.available() === id && epoch === this.epoch) {
      $('nearby-lists').hidden = false;
      this.heardBluetooth(bluetooth);
      $('nearby-note').textContent = '';
    }
    $('nearby-look').disabled = false;
  }

  heard(name, detail, title = '') {
    const item = Object.assign(document.createElement('li'), {title});
    item.append(Object.assign(document.createElement('b'), {textContent: name}));
    item.append(Object.assign(document.createElement('span'), {textContent: detail}));
    return item;
  }

  heardBluetooth({supported, links, heard}) {
    if (!supported) {
      $('nearby-bluetooth').replaceChildren(this.heard('Needs newer software', 'Gateway software 0.2.5 or later lists Bluetooth.'));
      return;
    }
    const named = heard.filter((device) => device.name);
    const unnamed = heard.filter((device) => !device.name);
    const rows = [
      ...links.map((link) => this.heard(ROLES[link.role] ?? link.role, 'Connected to the gateway', link.address)),
      ...named.map((device) => this.heard(device.name, strength(device.signal), `${device.address}, ${device.signal} dBm`)),
      ...unnamed.slice(0, SHOWN_UNNAMED).map((device) => this.heard('Device with no name', strength(device.signal), `${device.address}, ${device.signal} dBm`)),
    ];
    if (unnamed.length > SHOWN_UNNAMED) rows.push(this.heard(`${unnamed.length - SHOWN_UNNAMED} more with no name`, 'Further away'));
    $('nearby-bluetooth').replaceChildren(...(rows.length ? rows : [this.heard('Nothing heard', 'Nothing nearby is advertising.')]));
  }
}
