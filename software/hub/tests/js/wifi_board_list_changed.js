// Runs wifi-panel.js's WifiPanel against a stand-in page, for tests/test_two_gateways.py (review of P3CC): in a room with no
// gateway of its own, A is chosen and its list is slow; Devices is opened again and the list of boards has only B that
// may be chosen now. The page takes B, and A's list, coming last, is let go: the page and a Forget stay B's. While the
// list of boards is being asked for, Look for networks and Bluetooth's Look ask nothing.
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync(process.argv[2], 'utf8').replace(/^export /gm, '');
const box = () => ({hidden: false, textContent: '', disabled: false, value: '', children: [], dataset: {}, on: {},
  addEventListener(type, handler) { this.on[type] = handler; }, replaceChildren(...kids) { this.children = kids; },
  append(...kids) { this.children.push(...kids); }, focus() {}});
const els = {};
const ctx = {console, JSON, Math, Number, Array, Object, Promise, Set, Map, Date, setTimeout, out: {},
  document: {getElementById: (id) => (els[id] = els[id] || box()), createElement: () => box()}, els};
vm.createContext(ctx);
vm.runInContext(`${src}
const A = {name: 'Gateway A', this: false, known: true, serial: 'AAAA0001', jlink: '101'};
const B = {name: 'Gateway B', this: false, known: true, serial: 'BBBB0002', jlink: '202'};
const asked = [];
let listing = {own: false, boards: [{jlink: '101', gateway: 'Gateway A', this: false, can: true},
                                    {jlink: '202', gateway: 'Gateway B', this: false, can: true}]};
let releaseA, releaseList;
const heldA = new Promise((done) => { releaseA = done; });
let heldList = Promise.resolve();
const reply = (body) => ({ok: true, status: 200, json: async () => body});
globalThis.fetch = (url, options = {}) => {
  asked.push((options.method ?? 'GET') + ' ' + url + (options.body ? ' ' + JSON.parse(options.body).seen_jlink : ''));
  if (url.endsWith('/boards')) return heldList.then(() => reply(listing));
  if (options.method === 'POST') return Promise.resolve({ok: false, status: 409, json: async () => ({detail: 'stand-in'})});
  if (url.includes('jlink=101')) return heldA.then(() => reply({plugged_in: true, networks: [{ssid: 'A-saved'}, {ssid: 'Shared'}], computer: null, usb: A}));
  return Promise.resolve(reply({plugged_in: true, networks: [{ssid: 'B-saved'}, {ssid: 'Shared'}], computer: null, usb: B}));
};
(async () => {
  const panel = new WifiPanel(() => ({id: 'gw-2', kind: 'gateway'}));
  panel.render = () => {};
  await panel.load();                       // two may be chosen: none is yet
  const slowA = panel.choose('101');        // A chosen, its list slow
  listing = {own: false, boards: [{jlink: '202', gateway: 'Gateway B', this: false, can: true},
                                  {jlink: '303', gateway: 'Gateway C', this: false, can: false}]};
  await panel.load();                       // Devices again: B is the one that may be chosen now
  releaseA();
  await slowA;
  await panel.forget('Shared', panel.seenBoard);
  out.list_changed = {asked: asked.splice(0), jlink: panel.jlink, saved: panel.saved.map((n) => n.ssid), seen: panel.seenBoard};
  heldList = new Promise((done) => { releaseList = done; });
  panel.sourceId = null;
  const loading = panel.load();             // the list of boards asked for again, and slow
  await panel.listen();
  await panel.look();
  out.while_listing = {asked: asked.splice(0), choosing: panel.choosing};
  releaseList();
  await loading;
  console.log(JSON.stringify(out));
})();
`, ctx);
