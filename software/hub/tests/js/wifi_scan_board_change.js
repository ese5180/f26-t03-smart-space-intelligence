// Runs wifi-panel.js's WifiPanel against a stand-in page, for tests/test_ota_review.py (review of P3BZ, B-170): a room
// with no board known shows A; B is plugged in instead and Look for networks pressed, so the scan is B's. What is shown
// and what a change carries must then all be B's, and a row drawn for A must still say A.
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
const A = {name: null, this: false, known: false, serial: 'AAAA0001', jlink: '101'};
const B = {name: null, this: false, known: false, serial: 'BBBB0002', jlink: '102'};
const writes = [];
let lists = 0;
let release;
const held = new Promise((done) => { release = done; });
const reply = (body) => ({ok: true, status: 200, json: async () => body});
globalThis.fetch = (url, options = {}) => {
  if (url.endsWith('/scan')) return Promise.resolve(reply({plugged_in: true, networks: [{ssid: 'B-near', signal: -50}], computer: null, usb: B}));
  if (options.method === 'POST') {   // a change: kept to be given to the Hub itself, and refused here
    const body = JSON.parse(options.body);
    writes.push({path: url.slice('/api/wifi/gw-1'.length), ssid: body.ssid, seen_serial: body.seen_serial, seen_jlink: body.seen_jlink});
    return Promise.resolve({ok: false, status: 409, json: async () => ({detail: 'stand-in'})});
  }
  lists += 1;   // what the board on USB holds, now B
  return held.then(() => reply({plugged_in: true, networks: [{ssid: 'B-saved'}, {ssid: 'Shared'}], computer: null, usb: B}));
};
const rows = () => els['wifi-list'].children.filter((item) => item.children[0] && item.children[0].children.length).map((item) => {
  const [pick, forget] = item.children[0].children;
  return {ssid: pick.children[1].children[0].textContent, forget};
});
const shown = (panel) => ({saved: panel.saved.map((n) => n.ssid), near: panel.near && panel.near.map((n) => n.ssid),
  rows: rows().map((row) => row.ssid), seen: panel.seenBoard, here: els['wifi-here'].textContent});
(async () => {
  const panel = new WifiPanel(() => ({id: 'gw-1', kind: 'gateway'}));
  panel.sourceId = 'gw-1';
  panel.show({plugged_in: true, networks: [{ssid: 'A-saved'}, {ssid: 'Shared'}], computer: null, usb: A});
  out.a_shown = shown(panel);
  const forA = rows().find((row) => row.ssid === 'Shared').forget;
  const listening = panel.listen();
  for (let i = 0; i < 50 && !lists; i += 1) await new Promise((done) => setTimeout(done, 0));
  out.while_reading = shown(panel);
  release();
  await listening;
  out.b_read = shown(panel);
  const forB = rows().find((row) => row.ssid === 'Shared').forget;
  await forA.on.click();   // A's row, clicked as it went
  await forB.on.click();
  out.writes = writes;
  console.log(JSON.stringify(out));
})();
`, ctx);
