// Runs wifi-panel.js's WifiPanel against a stand-in page, for tests/test_two_gateways.py (the user, 11/26): with two
// gateways plugged in by USB and the room having none of its own yet, the panel asks which one to set up, offers no
// other room's, reads nothing until one is chosen, and then reads, listens and writes on that one alone.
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
const B = {name: 'Gateway 2', this: false, known: true, serial: 'F4CE360016BC', jlink: '001050785123'};
const asked = [];
let listing = {own: false, boards: [
  {jlink: '001050764645', gateway: 'Gateway 1', this: false, can: false},
  {jlink: '001050785123', gateway: 'Gateway 2', this: false, can: true},
  {jlink: '1050700003', gateway: null, this: false, can: true}]};
const reply = (body) => ({ok: true, status: 200, json: async () => body});
globalThis.fetch = (url, options = {}) => {
  asked.push((options.method ?? 'GET') + ' ' + url + (options.body ? ' ' + JSON.parse(options.body).seen_jlink : ''));
  if (url.endsWith('/boards')) return Promise.resolve(reply(listing));
  if (url.includes('/scan')) return Promise.resolve(reply({plugged_in: true, networks: [{ssid: 'B-near', signal: -50}], computer: null, usb: B}));
  return Promise.resolve(reply({plugged_in: true, networks: [{ssid: 'Fei-House'}, {ssid: 'Fei_House_No.2'}], computer: null, usb: B}));
};
(async () => {
  const panel = new WifiPanel(() => ({id: 'gw-2', kind: 'gateway'}));
  panel.render = () => {};
  await panel.load();
  const options = els['wifi-board'].children;
  out.unchosen = {asked: asked.splice(0), shown: !els['wifi-board-line'].hidden, jlink: panel.jlink,
    said: els['wifi-note'].textContent, options: options.map((o) => [o.value, o.disabled, o.textContent])};
  await panel.choose('001050785123');
  await panel.listen();
  await panel.forget('Fei_House_No.2', panel.seenBoard);
  out.chosen = {asked: asked.splice(0), jlink: panel.jlink, saved: panel.saved.map((n) => n.ssid), seen: panel.seenBoard};
  listing = {own: false, boards: [listing.boards[0], listing.boards[1]]};
  panel.sourceId = null;   // the room again, as a page opened anew: the one other room's board leaves one to choose
  await panel.load();
  out.one_left = {asked: asked.splice(0), jlink: panel.jlink};
  listing = {own: true, boards: listing.boards};
  panel.sourceId = null;
  await panel.load();
  out.own = {asked: asked.splice(0), jlink: panel.jlink, shown: !els['wifi-board-line'].hidden};
  console.log(JSON.stringify(out));
})();
`, ctx);
