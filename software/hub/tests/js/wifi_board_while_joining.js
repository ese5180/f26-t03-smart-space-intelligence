// Runs wifi-panel.js's WifiPanel against a stand-in page, for tests/test_two_gateways.py (review of P3CD): in a room with no
// gateway of its own, A chosen and a network being joined on it: the list of gateways cannot be changed meanwhile, a
// choice of B then is refused and the list shows A again, and a Forget after goes to A, the gateway shown.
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
const asked = [];
const listing = {own: false, boards: [{jlink: '101', gateway: 'Gateway A', this: false, can: true},
                                      {jlink: '202', gateway: 'Gateway B', this: false, can: true}]};
const reply = (body) => ({ok: true, status: 200, json: async () => body});
globalThis.fetch = (url, options = {}) => {
  asked.push((options.method ?? 'GET') + ' ' + url + (options.body ? ' ' + JSON.parse(options.body).seen_jlink : ''));
  if (url.endsWith('/boards')) return Promise.resolve(reply(listing));
  if (options.method === 'POST') return Promise.resolve({ok: false, status: 409, json: async () => ({detail: 'stand-in'})});
  return Promise.resolve(reply({plugged_in: true, networks: [{ssid: 'A-saved'}, {ssid: 'Shared'}], computer: null, usb: A}));
};
(async () => {
  const panel = new WifiPanel(() => ({id: 'gw-2', kind: 'gateway'}));
  await panel.load();
  await panel.choose('101');
  panel.joining = 'Shared';   // a network being joined on A
  panel.render();
  const locked = els['wifi-board'].disabled;
  els['wifi-board'].value = '202';   // chosen on the page all the same
  await panel.choose('202');
  out.while_joining = {locked, shown: els['wifi-board'].value, jlink: panel.jlink};
  panel.joining = null;
  panel.render();
  out.after = {unlocked: !els['wifi-board'].disabled};
  asked.splice(0);
  await panel.forget('Shared', panel.seenBoard);
  out.forget = asked.splice(0);
  console.log(JSON.stringify(out));
})();
`, ctx);
