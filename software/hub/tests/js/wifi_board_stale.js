// Runs wifi-panel.js's WifiPanel against a stand-in page, for tests/test_two_gateways.py (review of P3CB): in a room with no
// gateway of its own, A chosen and then B; A's list comes back after B's. The page stays B's and a Forget on it goes to B.
// Before anything is chosen, Look for networks and Bluetooth's Look ask nothing; one board plugged in that is another
// room's is not read.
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
let releaseA;
const heldA = new Promise((done) => { releaseA = done; });
const reply = (body) => ({ok: true, status: 200, json: async () => body});
globalThis.fetch = (url, options = {}) => {
  asked.push((options.method ?? 'GET') + ' ' + url + (options.body ? ' ' + JSON.parse(options.body).seen_jlink : ''));
  if (url.endsWith('/boards')) return Promise.resolve(reply(listing));
  if (options.method === 'POST') return Promise.resolve({ok: false, status: 409, json: async () => ({detail: 'stand-in'})});
  if (url.includes('jlink=101')) return heldA.then(() => reply({plugged_in: true, networks: [{ssid: 'A-saved'}, {ssid: 'Shared'}], computer: null, usb: A}));
  return Promise.resolve(reply({plugged_in: true, networks: [{ssid: 'B-saved'}, {ssid: 'Shared'}], computer: null, usb: B}));
};
(async () => {
  const panel = new WifiPanel(() => ({id: 'gw-2', kind: 'gateway'}));
  panel.render = () => {};
  await panel.load();
  await panel.listen();
  await panel.look();
  out.before_choice = {asked: asked.splice(0), choosing: panel.choosing};
  const first = panel.choose('101');
  await panel.choose('202');
  releaseA();
  await first;
  await panel.forget('Shared', panel.seenBoard);
  out.late_answer = {asked: asked.splice(0), jlink: panel.jlink, saved: panel.saved.map((n) => n.ssid), seen: panel.seenBoard};
  listing = {own: false, boards: [{jlink: '101', gateway: 'Gateway A', this: false, can: false}]};
  panel.sourceId = null;
  await panel.load();
  out.other_rooms_alone = {asked: asked.splice(0), choosing: panel.choosing, said: els['wifi-note'].textContent};
  console.log(JSON.stringify(out));
})();
`, ctx);
