import {NetworkMap} from './network.js';
import {RoomStage} from './stage/stage.js';
import {ZoneEditor} from './zones.js';

const $ = (id) => document.getElementById(id);
const REPLAY_TAB = 'replay';
const TIMELINE_LIMIT = 300;
const AXIS_WINDOW_MS = 15 * 60 * 1000;
const RESTART_SHOWN_MS = 10 * 60 * 1000;
const SWAP_NOTE = 'A measured image swap takes about 90 s.';
const ROOM_API = '/api/rooms/default';
const PAGES = ['room', 'network', 'zones', 'events', 'replay'];
const SOURCE_NAMES = {live_radar: 'LIVE RADAR', replay: 'REPLAY', synthetic: 'SIMULATED'};
const ZONE_WORDS = {occupied: 'Occupied', empty: 'Empty', unknown: 'Unknown'};
const HEADINGS = {away: 'away from the radar', toward: 'toward the radar', left: 'left', right: 'right'};
const HISTORY_EVENTS = new Set(['gateway.version', 'gateway.confirmed', 'gateway.updated', 'gateway.restart_done']);
const AXIS_QUIET = new Set(['radar.link', 'light.link', 'zone.left']);
const LINE_COLORS = {data: 'var(--cobalt)', night: 'var(--amber)', curtain: 'var(--green)', firmware: 'var(--porcelain)'};

const seconds = (ms) => `${(ms / 1000).toFixed(1)} s`;
const duration = (ms) => {
  const total = Math.max(0, Math.round(ms / 1000));
  return total < 60 ? `${total} s` : `${Math.floor(total / 60)} min ${total % 60} s`;
};
const clock = (ms) => {
  const total = Math.max(0, Math.floor(ms / 1000));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`;
};
const uptime = (ms) => {
  const total = Math.floor(ms / 1000);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor(total / 60) % 60;
  return `${hours ? `${hours} h ` : ''}${minutes} min ${total % 60} s`;
};
const time = (ms) => new Date(ms).toLocaleTimeString('en-GB');

const ALERT_TEXT = {
  gateway_lost: (a) => `Gateway silent for ${duration(a.silent_ms)}. Check its power and Wi-Fi.`,
  radar_stale: () => 'Radar subscribed but silent for 5 s. Zones read Unknown until it reports.',
  radar_down: (a) => `Radar node not connected for ${duration(a.down_ms)}. Check the XIAO has power.`,
  radar_unstable: (a) => `Radar link needed ${a.attempts} connection attempts in a minute.`,
  frames_low: (a) => `Receiving ${a.fps} of ${a.expected_fps} radar frames each second.`,
  frames_dropped: (a) => `The radar node could not send ${a.drops} frames in the last minute.`,
};
const ALERT_NAMES = {
  gateway_lost: 'gateway silent', radar_stale: 'radar silent', radar_down: 'radar not connected',
  radar_unstable: 'repeated reconnects', frames_low: 'low frame rate', frames_dropped: 'dropped frames',
};
const TIMELINE_TEXT = {
  'link.connected': (d) => `Gateway connected${d.address ? ` at ${d.address}` : ''}`,
  'link.lost': (d) => `Gateway link lost: ${d.reason}`,
  'gateway.rebooted': (d) => `Gateway restarted, up ${seconds(d.uptime_ms)}`,
  'gateway.version': (d) => `Firmware ${d.version}${d.confirmed ? '' : ', running as a test image'}`,
  'gateway.confirmed': (d) => `Firmware ${d.version} confirmed itself`,
  'gateway.version_unreported': () => 'This firmware does not report its version',
  'gateway.updated': (d) => `Update finished in ${duration(d.frame_ms - d.lost_ms)}`,
  'gateway.restart_done': (d) => `Restart finished in ${duration(d.frame_ms - d.lost_ms)}`,
  'radar.link': (d) => `Radar link ${d.link}`,
  'light.link': (d) => `Light link ${d.link}`,
  'radar.first_frame': (d) => `First radar frame, number ${d.frame}`,
  'radar.stale': () => 'Radar silent for 5 s, marked Stale',
  'radar.resumed': () => 'Radar reporting again',
  'radar.rebooted': () => 'Radar node restarted',
  'alert.raised': (d) => ALERT_TEXT[d.key]?.(d) ?? d.key,
  'alert.cleared': (d) => `Cleared: ${ALERT_NAMES[d.key] ?? d.key}`,
  'zone.entered': (d) => `Track ${d.track} entered ${d.name}`,
  'zone.left': (d) => `Track ${d.track} left ${d.name}${d.heading ? `, heading ${HEADINGS[d.heading]}` : ''}`,
  'zone.state': (d) => `${d.name}: ${ZONE_WORDS[d.state]}`,
  'room.saved': (d) => `Layout version ${d.version} saved with ${d.zones} ${d.zones === 1 ? 'zone' : 'zones'}`,
};
const describe = (entry) => TIMELINE_TEXT[entry.kind]?.(entry.detail) ?? entry.kind;
const eventGroup = (kind) => (kind.startsWith('alert.') ? 'alert' : kind.startsWith('zone.') || kind === 'room.saved' ? 'zone' : 'device');

const stage = new RoomStage($('stage'), $('zone-overlay'));
const editor = new ZoneEditor(stage, $('zone-overlay'), renderZoneForm);
const network = new NetworkMap($('network-map'), selectStation);
let hub = null;
let selected = null;
let page = 'room';
let station = 'gateway';
let timeline = [];
let history = [];

function current() {
  return hub?.gateways.find((g) => g.id === selected) ?? null;
}

function chooseDefault() {
  if (selected || !hub) return;
  const choice = hub.gateways.find((g) => g.kind === 'gateway') ?? hub.gateways.find((g) => g.kind === 'simulator');
  if (choice) selectSource(choice.id);
  else selectSource(REPLAY_TAB);
}

async function selectSource(id) {
  selected = id;
  stage.clear();
  timeline = [];
  render();
  renderEvents();
  loadRecordings();
  loadHistory();
  await loadTimeline();
}

async function loadTimeline() {
  const asked = selected;
  const response = await fetch(`/api/timeline?gateway=${encodeURIComponent(asked)}&limit=${TIMELINE_LIMIT}`);
  if (response.ok && asked === selected) {
    timeline = await response.json();
    renderEvents();
    renderStrip(current());
  }
}

async function loadHistory() {
  const asked = selected;
  if (!asked || asked === REPLAY_TAB) {
    history = [];
    renderDetail(current());
    return;
  }
  const response = await fetch(`/api/devices/${encodeURIComponent(asked)}/history`);
  if (response.ok && asked === selected) {
    history = await response.json();
    renderDetail(current());
  }
}

async function loadRecordings() {
  const list = await (await fetch('/api/recordings')).json();
  $('recording-rows').replaceChildren(...list.map((item) => {
    const row = document.createElement('tr');
    const name = document.createElement('td');
    name.textContent = item.name;
    const size = document.createElement('td');
    size.className = 'number';
    size.textContent = `${(item.bytes / 1e6).toFixed(1)} MB`;
    const action = document.createElement('td');
    action.className = 'number';
    const button = Object.assign(document.createElement('button'), {type: 'button', className: 'button', textContent: 'Play'});
    button.addEventListener('click', () => play(item.name));
    action.append(button);
    row.append(name, size, action);
    return row;
  }));
}

async function play(recording) {
  await fetch('/api/replay', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({recording, speed: Number($('speed').value)})});
  stage.clear();
  timeline = [];
  location.hash = 'room';
  await selectSource(REPLAY_TAB);
}

function renderSources() {
  const tabs = [];
  for (const g of hub?.gateways ?? []) {
    if (g.kind === 'gateway') tabs.push([g.id, g.address ? `Gateway ${g.address.split(':')[0]}` : 'Searching for gateway']);
    if (g.kind === 'simulator') tabs.push([g.id, 'Simulated']);
  }
  tabs.push([REPLAY_TAB, 'Replay']);
  const nav = $('sources');
  const signature = tabs.map((t) => t.join('=')).join('|');
  if (nav.dataset.tabs !== signature) {
    nav.dataset.tabs = signature;
    nav.replaceChildren(...tabs.map(([id, label]) => {
      const button = Object.assign(document.createElement('button'), {type: 'button', textContent: label});
      button.dataset.id = id;
      button.addEventListener('click', () => selectSource(id));
      return button;
    }));
  }
  for (const button of nav.children) button.setAttribute('aria-pressed', String(button.dataset.id === selected));
}

function renderSourceLabel() {
  const label = $('source-label');
  const source = stage.fresh() ? stage.frame?.source : null;  // Names what is on screen now.
  label.dataset.source = source ?? 'none';
  label.textContent = SOURCE_NAMES[source] ?? 'No data';
  $('clock').textContent = time(Date.now());
}

function dataLine(g) {
  if (!g) return {state: 'down', word: 'No source', detail: 'Choose a gateway or a recording'};
  if (!g.connected) {
    return {state: 'down', word: g.kind === 'replay' ? 'Not playing' : 'Suspended', detail: g.kind === 'replay' ? 'Start a recording' : 'No packets from the gateway'};
  }
  const rate = `${g.link.fps_10s.toFixed(1)} of ${g.link.expected_fps} frames/s`;
  if (g.radar.state === 'online') {
    const delayed = g.alerts.some((a) => ['frames_low', 'frames_dropped', 'radar_unstable'].includes(a.key));
    return delayed ? {state: 'delay', word: 'Minor delays', detail: rate} : {state: 'good', word: 'Good service', detail: rate};
  }
  if (g.radar.state === 'stale') return {state: 'delay', word: 'Part suspended', detail: 'Radar silent'};
  if (g.radar.state === 'connecting') return {state: 'delay', word: 'Connecting', detail: 'BLE setup in progress'};
  return {state: 'down', word: 'Suspended', detail: 'Radar node not connected'};
}

function nightLine(g) {
  return g?.light.state === 'online'
    ? {state: 'good', word: 'Node connected', detail: 'No light commands yet'}
    : {state: 'planned', word: 'Planned', detail: 'Bedside to bathroom door'};
}

function renderServices(g) {
  const data = dataLine(g);
  stage.setDataLine(data.state !== 'down');
  const gw = g?.gateway;
  const firmware = gw?.version
    ? {state: gw.confirmed ? 'good' : 'delay', word: gw.version, detail: gw.confirmed ? 'Confirmed image' : 'Running as a test image'}
    : {state: 'planned', word: gw?.version_state === 'waiting' ? 'Asking' : 'Not reported', detail: g ? 'Gateway firmware' : 'No gateway'};
  const rows = [['data', 'Data line', data], ['night', 'Night path', nightLine(g)],
    ['curtain', 'Curtain line', {state: 'planned', word: 'Planned', detail: 'Gesture to curtain'}], ['firmware', 'Firmware', firmware]];
  $('services').replaceChildren(...rows.map(([id, name, line]) => {
    const row = document.createElement('li');
    const mark = document.createElement('i');
    mark.className = 'line-mark';
    mark.dataset.state = line.state;
    mark.style.setProperty('--ink', LINE_COLORS[id]);
    const title = Object.assign(document.createElement('b'), {textContent: name});
    const word = Object.assign(document.createElement('span'), {textContent: line.word});
    const detail = Object.assign(document.createElement('small'), {textContent: line.detail});
    row.append(mark, title, word, detail);
    return row;
  }));
  return data;
}

function renderZones(g) {
  const zones = g?.zones ?? [];
  stage.setZones(zones);
  if (!zones.length) {
    $('zones').replaceChildren(Object.assign(document.createElement('li'), {className: 'empty', textContent: 'No zones yet.'}));
    return;
  }
  $('zones').replaceChildren(...zones.map((zone) => {
    const item = document.createElement('li');
    item.dataset.state = zone.state;
    const name = Object.assign(document.createElement('button'), {type: 'button', textContent: zone.name});
    name.addEventListener('click', () => {
      location.hash = 'zones';
    });
    const state = document.createElement('span');
    state.textContent = zone.tracks.length ? `${ZONE_WORDS[zone.state]}, track ${zone.tracks.join(', ')}` : ZONE_WORDS[zone.state];
    item.append(name, state);
    return item;
  }));
}

function renderNotices(g) {
  const list = $('alerts');
  const alerts = g?.alerts ?? [];
  list.hidden = !alerts.length;
  if (list.dataset.keys !== alerts.map((a) => a.key).join('|')) {
    list.dataset.keys = alerts.map((a) => a.key).join('|');
    list.replaceChildren(...alerts.map((alert) => {
      const item = document.createElement('li');
      item.dataset.level = alert.level;
      return item;
    }));
  }
  alerts.forEach((alert, index) => {
    list.children[index].textContent = ALERT_TEXT[alert.key]?.(alert) ?? alert.key;
  });
}

function roomMessage(g) {
  if (page === 'zones') return '';
  if (selected === REPLAY_TAB && !g) return 'Choose a recording on the Replay page.';
  if (!g) return 'No gateway configured.';
  if (stage.fresh()) return '';
  if (g.kind === 'replay' && !g.connected) return hub.replay.running ? 'Silence in the recording.' : 'Replay finished.';
  if (!g.connected) return g.error || `Waiting for the gateway at ${g.address}.`;
  if (g.radar.state === 'offline') return 'Gateway connected. Waiting for the radar node.';
  if (g.radar.state === 'connecting') return 'Radar node connecting.';
  if (g.radar.frame_age_ms !== null) return `Last radar frame ${seconds(g.radar.frame_age_ms)} ago. Position hidden.`;
  return 'Waiting for radar frames.';
}

function renderRoomMessage(g) {
  const text = roomMessage(g);
  const element = $('room-message');
  element.hidden = !text;
  element.textContent = text;
}

function strip(signature, build) {
  const box = $('strip');
  if (box.dataset.signature === signature) return false;
  box.dataset.signature = signature;
  box.replaceChildren(...build());
  return true;
}

function heading(title, note, extra = []) {
  const head = Object.assign(document.createElement('div'), {className: 'strip-head'});
  head.append(Object.assign(document.createElement('h2'), {textContent: title}));
  if (note) head.append(Object.assign(document.createElement('p'), {textContent: note}));
  head.append(...extra);
  return head;
}

function simulateButton(g) {
  if (g?.kind !== 'simulator') return [];
  const button = Object.assign(document.createElement('button'), {type: 'button', className: 'button primary', textContent: 'Simulate firmware update'});
  button.addEventListener('click', () => fetch('/api/sim/update', {method: 'POST'}));
  return [button];
}

function stop(label, value, done) {
  const element = Object.assign(document.createElement('div'), {className: done ? 'stop done' : 'stop'});
  element.append(Object.assign(document.createElement('b'), {textContent: value}), Object.assign(document.createElement('span'), {textContent: label}));
  return element;
}

function restartHeadline(record) {
  const before = record.version_before ?? 'not reported';
  if (!record.frame_ms) return 'Gateway restarted. Line reopening.';
  const elapsed = duration(record.frame_ms - record.lost_ms);
  if (record.updated) return `Updated ${before} to ${record.version_after ?? 'not reported'} in ${elapsed}`;
  return `Restarted on ${record.version_after ?? 'unreported firmware'} in ${elapsed}`;
}

function renderStrip(g) {
  const silent = g && !g.connected && g.gateway.last_packet_ms > 0 && g.kind !== 'replay';
  const record = g?.restart;
  if (silent) {
    const key = 'silent';
    strip(key, () => {
      const count = Object.assign(document.createElement('span'), {className: 'count', id: 'silent-count'});
      return [heading('Gateway line suspended', `since the last packet. ${SWAP_NOTE}`, []), count];
    });
    const count = $('silent-count');
    if (count) count.textContent = clock(Date.now() - g.gateway.last_packet_ms);
    return;
  }
  const clockNow = g?.kind === 'replay' ? g.gateway.last_packet_ms : Date.now();
  if (record && (!record.frame_ms || clockNow - record.frame_ms < RESTART_SHOWN_MS)) {
    const span = (from, to) => (from !== null && to !== null ? seconds(Math.max(0, to - from)) : 'Waiting');
    const key = `restart|${record.lost_ms}|${record.frame_ms}|${record.version_after}`;
    strip(key, () => {
      const stops = Object.assign(document.createElement('div'), {className: 'stops'});
      stops.append(stop('Bootloader', span(record.lost_ms, record.booted_ms), record.booted_ms !== null),
        stop('Boot to Wi-Fi', span(record.booted_ms, record.back_ms), record.back_ms !== null),
        stop('Wi-Fi to first radar frame', span(record.back_ms, record.frame_ms), record.frame_ms !== null));
      return [heading(restartHeadline(record), '', simulateButton(g)), stops];
    });
    return;
  }
  const events = timeline.filter((e) => !AXIS_QUIET.has(e.kind));
  const latest = events.at(-1);
  const end = Date.now();
  const key = `axis|${events.length}|${latest?.id}|${Math.floor(end / 15000)}|${g?.kind}`;
  strip(key, () => {
    const axis = Object.assign(document.createElement('div'), {className: 'axis'});
    for (const event of events) {
      const place = 100 - (end - event.t_ms) / AXIS_WINDOW_MS * 100;
      if (place < 0) continue;
      const mark = document.createElement('i');
      mark.style.left = `${place}%`;
      mark.dataset.kind = eventGroup(event.kind);
      mark.title = `${time(event.t_ms)} ${describe(event)}`;
      axis.append(mark);
    }
    const ends = Object.assign(document.createElement('div'), {className: 'axis-ends'});
    ends.append(Object.assign(document.createElement('span'), {textContent: '15 min ago'}), Object.assign(document.createElement('span'), {textContent: 'Now'}));
    return [heading('Latest', latest ? `${time(latest.t_ms)}  ${describe(latest)}` : 'Nothing yet', simulateButton(g)), axis, ends];
  });
}

function renderEvents() {
  const filter = $('event-filter').value;
  $('event-rows').replaceChildren(...timeline.filter((e) => filter === 'all' || eventGroup(e.kind) === filter).slice().reverse().map((entry) => {
    const row = document.createElement('tr');
    row.dataset.kind = eventGroup(entry.kind);
    row.append(Object.assign(document.createElement('td'), {textContent: time(entry.t_ms)}),
      Object.assign(document.createElement('td'), {textContent: describe(entry)}));
    return row;
  }));
}

function facts(rows) {
  const list = Object.assign(document.createElement('dl'), {className: 'facts'});
  list.append(...rows.flatMap(([name, value]) => [Object.assign(document.createElement('dt'), {textContent: name}),
    Object.assign(document.createElement('dd'), {textContent: value})]));
  return list;
}

const STATE_WORDS = {online: 'Online', connecting: 'Connecting', offline: 'Not connected', stale: 'Stale', unknown: 'Unknown'};

function stationDetail(g) {
  const gw = g?.gateway;
  const radar = g?.radar;
  const health = gw?.health ?? {};
  const known = (value) => value ?? 'Unknown';
  const planned = (name, note) => ({title: name, note, rows: []});
  switch (station) {
    case 'radar': return {title: 'Radar', note: 'Detects, tracks and predicts motion on the chip. No camera.', rows: [['State', STATE_WORDS[radar?.state] ?? 'Unknown'],
      ['Frame rate', radar ? `${radar.fps.toFixed(1)} /s` : 'Unknown'], ['Last frame', radar?.frame_age_ms != null ? `${seconds(radar.frame_age_ms)} ago` : 'None yet'], ['UART rate', known(radar?.status?.baud)]]};
    case 'xiao': return {title: 'XIAO radar node', note: 'Reads the radar over UART and sends each target list over BLE.', rows: [['BLE MTU', radar?.diag?.mtu || 'Unknown'],
      ['Dropped, last minute', g ? g.link.drops_60s : 'Unknown'], ['Connections, last minute', g ? g.link.attempts_60s : 'Unknown'], ['Sequence gaps', known(radar?.diag?.node_seq_gaps)],
      ['Parse errors', known(radar?.status?.parse_errors)], ['UART errors', known(radar?.status?.uart_errors)]]};
    case 'gateway': return {title: 'Gateway', note: 'Checks and forwards. Rules run on the Hub.', rows: [['Firmware', gw?.version ?? (gw?.version_state === 'waiting' ? 'Asking' : 'Not reported')],
      ['Image', gw?.confirmed === null || !gw ? 'Not reported' : gw.confirmed ? 'Confirmed' : 'Test image'], ['Build', gw?.build_id ?? 'Not reported'], ['Uptime', gw?.boot_id == null ? 'Unknown' : uptime(gw.uptime_ms)],
      ['Restarts seen', gw?.restarts ?? 'Unknown'], ['Address', g?.address || 'Searching']]};
    case 'hub': return {title: 'Hub', note: 'This computer. Records, judges zones and serves this window. Room positions stay here.', rows: [['Packets', gw?.packets ?? 'Unknown'], ['Gateway gaps', gw?.gaps ?? 'Unknown'],
      ['Duplicates', gw?.duplicates ?? 'Unknown'], ['Invalid', gw?.invalid ?? 'Unknown'], ['Queue drops', known(health.queue_drops)], ['Wi-Fi errors', known(health.wifi_errors)]]};
    case 'memfault': return planned('Memfault', 'Device health, uploaded over Wi-Fi HTTPS when started by hand. Carries no room positions.');
    case 'light': return {title: 'Light node', note: 'Four LED sections. The gateway has no command path yet.', rows: [['State', STATE_WORDS[g?.light.state] ?? 'Unknown'],
      ['Last ACK', g?.light.last_ack ? `Command ${g.light.last_ack.seq}, result ${g.light.last_ack.result}` : 'None yet']]};
    case 'curtain': return planned('Curtain node', 'Planned. Limit switches and travel timeout stay on the node.');
    case 'bed': return planned('Bed node', 'Planned. Two pressure strips. Not built.');
    case 'bathroom': return planned('Bathroom node', 'Planned. Presence inside the bathroom. Not built.');
    default: return planned('Entry node', 'Planned. Door contact. Not built.');
  }
}

function renderDetail(g) {
  const detail = stationDetail(g);
  const parts = [Object.assign(document.createElement('p'), {className: 'detail-title', textContent: detail.title}),
    Object.assign(document.createElement('p'), {className: 'detail-note', textContent: detail.note})];
  if (detail.rows.length) parts.push(facts(detail.rows));
  if (station === 'gateway' && history.length) {
    const box = Object.assign(document.createElement('section'), {className: 'history'});
    const list = document.createElement('ol');
    list.append(...history.slice(0, 8).map((entry) => {
      const item = document.createElement('li');
      item.append(Object.assign(document.createElement('time'), {textContent: new Date(entry.t_ms).toLocaleString('en-GB', {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'})}),
        Object.assign(document.createElement('span'), {textContent: describe(entry)}));
      return item;
    }));
    box.append(Object.assign(document.createElement('h3'), {textContent: 'Firmware history'}), list);
    parts.push(box);
  }
  $('network-detail').replaceChildren(...parts);
}

function renderNetwork(g) {
  const data = dataLine(g);
  network.update({data: data.state, light: nightLine(g).state, curtain: 'planned', sense: 'planned', health: 'good'}, station);
  renderDetail(g);
}

function selectStation(id) {
  station = id;
  renderNetwork(current());
}

function render() {
  const g = current();
  renderSources();
  renderNotices(g);
  renderServices(g);
  renderZones(g);
  renderRoomMessage(g);
  renderStrip(g);
  if (page === 'network') renderNetwork(g);
  $('replay-stop').disabled = !hub?.replay.running;
}

function renderZoneForm() {
  const zone = editor.selected;
  $('zone-fields').disabled = !zone;
  for (const [id, key] of [['zone-name', 'name'], ['zone-kind', 'kind'], ['zone-x0', 'x0'], ['zone-x1', 'x1'], ['zone-y0', 'y0'], ['zone-y1', 'y1']]) {
    const field = $(id);
    if (document.activeElement !== field) field.value = zone?.[key] ?? '';
  }
  $('zone-save').disabled = !editor.dirty;
  if (editor.dirty) $('zone-status').textContent = 'Not saved';
}

async function openEditor() {
  const [layout, versions] = await Promise.all([fetch(`${ROOM_API}/layout`), fetch(`${ROOM_API}/versions`)]
    .map((request) => request.then((r) => r.json())));
  if (page !== 'zones') return;
  editor.start(layout.zones);
  $('zone-status').textContent = layout.version ? `Version ${layout.version}` : 'Demo room zones, not saved yet';
  const picker = $('zone-versions');
  picker.replaceChildren(...versions.slice().reverse().map((v) => new Option(`Version ${v.version}, ${v.zones} ${v.zones === 1 ? 'zone' : 'zones'}`, v.version)));
  picker.disabled = $('zone-restore').disabled = !versions.length;
  renderZoneForm();
}

function setPage(next) {
  const leaving = page;
  page = PAGES.includes(next) ? next : 'room';
  const onStage = page === 'room' || page === 'zones';
  $('main').dataset.page = page;
  for (const link of document.querySelectorAll('.rail a[data-page]')) {
    if (link.dataset.page === page) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  $('stage').hidden = $('strip').hidden = !onStage;
  $('side-status').hidden = page !== 'room';
  $('side-zones').hidden = page !== 'zones';
  $('views').hidden = page === 'zones';
  $('page-network').hidden = page !== 'network';
  $('page-events').hidden = page !== 'events';
  $('page-replay').hidden = page !== 'replay';
  stage.setActive(onStage);
  if (leaving === 'zones' && page !== 'zones') {
    editor.stop();
    if (page === 'room') stage.setView('model');
  }
  if (page === 'zones') {
    stage.setView('plan');
    openEditor();
  }
  if (page === 'replay') loadRecordings();
  render();
  renderEvents();
}

function connect() {
  const socket = new WebSocket(`ws://${location.host}/ws/live`);
  socket.addEventListener('open', () => {
    $('hub-lost').hidden = true;
    if (selected) loadTimeline();
  });
  socket.addEventListener('close', () => {
    $('hub-lost').hidden = false;
    setTimeout(connect, 1000);
  });
  socket.addEventListener('message', (event) => {
    const message = JSON.parse(event.data);
    if (message.type === 'state') {
      hub = message;
      chooseDefault();
      render();
    } else if (message.type === 'frame' && message.gateway === selected) {
      stage.setFrame(message);
    } else if (message.type === 'timeline' && message.entry.gateway === selected) {
      timeline.push(message.entry);
      if (timeline.length > TIMELINE_LIMIT) timeline.shift();
      renderStrip(current());
      if (page === 'events') renderEvents();
      if (HISTORY_EVENTS.has(message.entry.kind)) loadHistory();
    }
  });
}

stage.onSelect = (kind, id) => {
  if (kind === 'device') {
    station = id;
    location.hash = 'network';
  } else {
    location.hash = 'zones';
  }
};

for (const button of $('views').children) {
  button.addEventListener('click', () => {
    stage.setView(button.dataset.view);
    for (const other of $('views').children) other.setAttribute('aria-pressed', String(other === button));
  });
}

$('replay-stop').addEventListener('click', () => fetch('/api/replay', {method: 'DELETE'}));
$('event-filter').addEventListener('change', renderEvents);
$('zone-add').addEventListener('click', () => editor.add());
$('zone-remove').addEventListener('click', () => editor.remove());
$('zone-name').addEventListener('input', (event) => editor.update({name: event.target.value}));
$('zone-kind').addEventListener('change', (event) => editor.update({kind: event.target.value}));
for (const key of ['x0', 'x1', 'y0', 'y1']) {
  $(`zone-${key}`).addEventListener('input', (event) => {
    if (event.target.value !== '') editor.update({[key]: Number(event.target.value)});
  });
}

async function saveZones(request) {
  const response = await request;
  if (response.ok) {
    await openEditor();
    return;
  }
  const body = await response.json().catch(() => null);
  const detail = body?.detail;
  $('zone-status').textContent = Array.isArray(detail) ? detail[0].msg.replace(/^Value error, /, '') : detail ?? 'The Hub refused this layout.';
}

$('zone-tools').addEventListener('submit', (event) => {
  event.preventDefault();
  saveZones(fetch(`${ROOM_API}/layout`, {method: 'PUT', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({zones: editor.zones})}));
});
$('zone-restore').addEventListener('click', () => {
  saveZones(fetch(`${ROOM_API}/restore`, {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({version: Number($('zone-versions').value)})}));
});
$('zone-template').addEventListener('click', () => saveZones(fetch(`${ROOM_API}/template`, {method: 'POST'})));

addEventListener('hashchange', () => setPage(location.hash.slice(1)));

setInterval(() => {
  const g = current();
  renderSourceLabel();
  renderRoomMessage(g);
  if (g && !g.connected) renderStrip(g);
}, 250);

setPage(location.hash.slice(1));
connect();
