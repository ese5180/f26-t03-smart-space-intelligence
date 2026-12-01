// The Software page: everything the teaching team asks to see, one row and one button each.
import {icon} from './devices.js';
import {postConfirmed} from './guard.js';

const $ = (id) => document.getElementById(id);
const ROWS = [
  {id: 'link-radar', title: 'Radar over Bluetooth', note: 'The radar node sends what it sees to the gateway.'},
  {id: 'link-wifi', title: 'Room data over Wi-Fi', note: 'The gateway sends it on to this computer.'},
  {id: 'report', title: 'Health report to the cloud', note: 'The gateway sends its health and how many tracks the room had over HTTPS, by itself every hour. Sending one now needs the USB cable.', button: 'Send report'},
  {id: 'crash', title: 'A crash is caught', note: 'The gateway crashes on purpose with Memfault\'s assert test, restarts, and sends the coredump and the reboot reason. Needs the USB cable. About 1 minute.', button: 'Crash it'},
  {id: 'slots', title: 'What is on the gateway', note: 'Reads both image slots by Bluetooth.', button: 'Read'},
  {id: 'update', title: 'Signed update over Bluetooth', note: 'No phone needed. About 4 minutes, and the room goes unseen for 2½ minutes of it.'},
  {id: 'damaged', title: 'A damaged update is refused', note: '16 bytes of a good image are changed on the way. About 3 minutes.', button: 'Try it', live: true},
  {id: 'signature', title: 'A wrong signature is refused', note: 'The same software, signed with a key made up on the spot. About 3 minutes.', button: 'Try it', live: true, sdk: true},
  {id: 'faulty', title: 'Faulty software goes back', note: 'Software that hangs before it can confirm itself. About 9 minutes.', button: 'Try it', live: true, faulty: true},
  {id: 'recover', title: 'Recovery over USB', note: 'Hold Button 1, press RESET and let go. LED 1 stays on. Then start. About 4 minutes.', button: 'Start', pick: true},
  {id: 'build', title: 'Build and sign here', note: 'Signs with the key on this computer. The key stays here.', sdk: true},
  {id: 'install', title: 'Install over USB', note: 'Writes the software through the J-Link. Settings and Wi-Fi stay. About 30 seconds.', button: 'Install', pick: true, sdk: true},
  {id: 'radar', title: 'Radar node software', note: 'Writes a file to the radar\'s XIAO. Needs its USB cable. About 30 seconds.', button: 'Write', pick: 'radar_images'},
];
const AT_REST = new Set(['idle', 'done', 'failed']);
// Results are each gateway's own, but for a build's (B-178: Gateway 2's update showed as Gateway 1's)
const GATEWAY_FREE = new Set(['build']);

function versionKey(text) {
  return text.split('.').map(Number);
}

function isNewer(a, b) {
  const [left, right] = [versionKey(a), versionKey(b)];
  for (let index = 0; index < 3; index += 1) {
    if (left[index] !== right[index]) return left[index] > right[index];
  }
  return false;
}

// With the date: a weekday alone made a result from 9 November read as this week's (UI review, 11/21)
function when(ms) {
  const date = new Date(ms);
  const today = new Date().toDateString() === date.toDateString();
  return today ? `today ${date.toLocaleTimeString('en-GB', {hour: '2-digit', minute: '2-digit'})}`
    : date.toLocaleString('en-GB', {weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});
}

export class SoftwarePage {
  constructor(gateway) {
    this.gateway = gateway;
    this.details = null;
    this.running = null;
    this.rows = new Map();
    $('software-list').replaceChildren(...ROWS.map((row) => this.build(row)));
  }

  build(row) {
    const item = document.createElement('li');
    item.dataset.job = row.id;
    const said = Object.assign(document.createElement('p'), {className: 'said', hidden: true});
    const log = Object.assign(document.createElement('pre'), {className: 'software-log', hidden: true});
    const words = document.createElement('div');
    words.append(Object.assign(document.createElement('h3'), {textContent: row.title}),
      Object.assign(document.createElement('p'), {className: 'hint', textContent: row.note}), said, log);
    const actions = Object.assign(document.createElement('div'), {className: 'software-do'});
    const entry = {item, said, log, actions, sign: icon('check')};
    if (row.pick) {
      entry.pick = document.createElement('select');
      entry.pick.setAttribute('aria-label', `Software for ${row.title}`);
      entry.pick.dataset.from = row.pick;
      actions.append(entry.pick);
    }
    if (row.id === 'install') {
      const label = Object.assign(document.createElement('label'), {className: 'switch'});
      entry.whole = Object.assign(document.createElement('input'), {type: 'checkbox'});
      label.append(entry.whole, ' New board');
      // with more than one board on USB, which is the new one is the person's to say (B-170)
      entry.board = Object.assign(document.createElement('select'), {hidden: true});
      entry.board.setAttribute('aria-label', 'Which board is the new one');
      entry.whole.addEventListener('change', () => this.chooseBoard(entry));
      actions.append(label, entry.board);
    }
    if (row.button || row.id === 'build' || row.id === 'update') {
      entry.button = Object.assign(document.createElement('button'), {type: 'button', className: 'button', textContent: row.button ?? ''});
      entry.button.addEventListener('click', () => (row.id === 'update' ? this.startUpdate() : this.start(row.id)));
      actions.append(entry.button);
    }
    item.append(entry.sign, words, actions);
    this.rows.set(row.id, entry);
    return item;
  }

  // A board that says nothing may be a new board or a gateway not running now, so the page asks which is new, one
  // board or several; the Hub says which can be chosen (review of P3BV, P3BW, B-170)
  async chooseBoard(entry) {
    entry.board.hidden = true;
    entry.board.replaceChildren();
    if (!entry.whole.checked) return;
    let boards = [];
    try {
      const response = await fetch(`/api/software/boards?gateway=${encodeURIComponent(this.gateway()?.id ?? '')}`);
      if (response.ok) boards = await response.json();
    } catch {
      return;
    }
    if (!entry.whole.checked || !boards.length) return;
    const label = (board) => `J-Link ${board.jlink}${board.this ? ` (this room's gateway, ${board.gateway})` : board.gateway ? ` (${board.gateway})` : ''}`;
    entry.board.replaceChildren(new Option('Which board is new?', ''),
      ...boards.map((board) => Object.assign(new Option(label(board), board.jlink), {disabled: !board.can})));
    const can = boards.filter((board) => board.can);
    if (can.length === 1) entry.board.value = can[0].jlink;   // the one there is, shown, and sent as seen
    entry.board.hidden = false;
  }

  async open() {
    try {
      const response = await fetch('/api/software');
      if (!response.ok) throw new Error('not read');
      this.details = await response.json();
    } catch {
      this.say('FallSentry Hub is not responding. Try again in a moment.');   // said, not left empty (review C5-13, B-082)
      return false;
    }
    for (const entry of this.rows.values()) {
      if (!entry.pick) continue;
      const chosen = entry.pick.value;
      entry.pick.replaceChildren(...this.choices(entry).map(([label, value]) => new Option(label, value)));
      if (chosen) entry.pick.value = chosen;
    }
    this.render();
    return true;
  }

  choices(entry) {
    if (entry.pick.dataset.from === 'radar_images') return this.details.radar_images.map((name) => [name.replace(/\.uf2$/, ''), name]);
    return this.details.images.map((image) => [image.name, image.name]);
  }

  newest(gateway) {
    return this.details?.images.find((image) => !gateway?.version || isNewer(image.version, gateway.version));
  }

  say(text) {
    const box = $('software-problem');
    box.textContent = text ?? '';
    box.hidden = !text;
  }

  // A refusal the person can lift (a new board on the cable) is asked about first
  async post(url, body, fallback) {
    this.say(null);
    const {ok, detail} = await postConfirmed(url, body);
    if (!ok && detail !== null) this.say(detail || fallback);
    return ok;
  }

  async start(job) {
    const entry = this.rows.get(job);
    const chosen = entry.board && !entry.board.hidden ? entry.board.value || null : null;
    if (entry.whole?.checked && !chosen) {
      this.say('Choose which board is the new one first, by its J-Link number.');
      return;
    }
    const gateway = this.gateway()?.id;   // whose it is, as it was asked for: the page may be on another by the answer
    const started = await this.post('/api/software', {gateway, job, image: entry.pick?.value ?? null,
      whole: entry.whole?.checked ?? false, jlink: chosen}, 'That could not start.');
    if (started) {  // the next update of the page is up to a second away, and a second click must not get through
      this.software = {...this.software, job, gateway: GATEWAY_FREE.has(job) ? null : gateway, stage: 'Starting', log: []};
      this.render();
    }
  }

  startUpdate() {
    const gateway = this.gateway();
    return this.post('/api/updates/start', {gateway: gateway?.id, image: this.newest(gateway)?.name, allow_older: false}, 'The update could not start.');
  }

  result(row, gateway, software, update) {
    if (row.id === 'link-radar') {
      const fps = gateway?.radar?.fps;
      const good = Boolean(gateway?.connected) && fps > 0;
      return {state: good ? 'good' : 'idle', words: good ? `${fps.toFixed(1)} updates each second` : 'Not reporting right now'};
    }
    if (row.id === 'link-wifi') {
      return {state: gateway?.connected ? 'good' : 'idle', words: gateway?.connected ? `Connected at ${gateway.address}` : 'Not connected right now'};
    }
    // an update is shown on its own gateway's page only (B-178)
    const ours = row.id === 'update' && !update.proof && (!update.gateway || update.gateway === gateway?.id);
    if (ours && !AT_REST.has(update.stage)) return {state: 'idle', words: 'Running'};
    // a build with no build id is known only by its version: said so, not shown as checked (review 9, B-057)
    if (ours && update.stage === 'done' && update.unchecked) return {state: 'idle', words: update.unchecked};
    if (ours && update.stage === 'done') return {state: 'good', words: `Updated to ${update.version}`};
    if (ours && update.stage === 'failed') return {state: 'bad', words: update.error};
    const last = this.lastResult(software, row.id, gateway);
    return last ? {state: last.good ? 'good' : 'bad', words: `${last.words}. ${when(last.t_ms)}`, log: last.log} : {state: 'idle', words: ''};
  }

  // This gateway's own last result; one kept from before results said whose, said so; another gateway's, none (B-178)
  lastResult(software, id, gateway) {
    if (GATEWAY_FREE.has(id)) return software.results?.[id];
    const own = software.results?.by_gateway?.[gateway?.id]?.[id];
    if (own) return own;
    const last = software.results?.[id];
    if (!last || last.gateway) return null;
    return {...last, words: `${last.words} (on a gateway not recorded)`};
  }

  showNow(software, update, gateway) {
    const job = software.job;
    $('software-now').hidden = !job;
    if (!job) return;
    // another gateway's job: its progress and log are on its own page; here, only why the buttons wait (B-178)
    if (software.gateway && software.gateway !== gateway?.id) {
      $('software-stage').textContent = 'Busy with another gateway. Its own page shows how it is going.';
      $('software-bar').hidden = true;
      $('software-log').hidden = true;
      return;
    }
    const sending = update.stage === 'sending' && update.proof;
    const step = software.step;
    $('software-stage').textContent = sending ? `Sending it: ${Math.round(update.sent / update.total * 100)}%` : software.stage;
    $('software-bar').hidden = !sending && !step;
    $('software-fill').style.width = `${sending ? update.sent / update.total * 100 : step ? step[0] / step[1] * 100 : 0}%`;
    $('software-log').hidden = !software.log?.length;
    $('software-log').textContent = (software.log ?? []).join('\n');
  }

  render() {
    const gateway = this.gateway();
    const software = this.software ?? {};
    const update = this.updateState ?? {stage: 'idle'};
    const busy = Boolean(software.job) || !AT_REST.has(update.stage);
    if (this.running && !software.job) this.open();
    this.running = software.job ?? null;
    this.showNow(software, update, gateway);
    const live = gateway?.kind === 'gateway' && gateway.connected;
    $('software-sum').textContent = this.details?.sdk === false ? 'Building needs the nRF Connect SDK v3.4.0 on this computer.' : 'What the teaching team asks to see, on the real gateway.';
    for (const row of ROWS) {
      const entry = this.rows.get(row.id);
      const {state, words, log} = this.result(row, gateway, software, update);
      entry.item.dataset.state = state;
      entry.said.textContent = words;
      entry.said.hidden = !words;
      entry.log.textContent = (log ?? []).join('\n');
      entry.log.hidden = !log?.length;
      entry.sign.replaceChildren(...icon(state === 'bad' ? 'alert' : 'check').childNodes);
      if (!entry.button) continue;
      const missing = (row.live && !live) || (row.sdk && this.details?.sdk === false) || (row.faulty && this.details?.faulty === false) || (row.pick && !entry.pick.options.length);
      if (row.id === 'update') {
        const newest = this.newest(gateway);
        entry.button.textContent = newest ? `Update to ${newest.version}` : 'Nothing newer';
        entry.button.disabled = busy || !newest || !live;
      } else {
        if (row.id === 'build') entry.button.textContent = this.details?.next ? `Build ${this.details.next}` : 'Build';
        entry.button.disabled = busy || Boolean(missing) || (row.id === 'build' && !this.details?.next);
      }
    }
  }

  show(hub) {
    this.software = hub?.software;
    this.updateState = hub?.update;
    this.render();
  }
}
