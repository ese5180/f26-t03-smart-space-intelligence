// Runs wifi-panel.js's WifiPanel against a stand-in page, for tests/test_gateway_wifi.py (review of P3BY, B-170): with
// another board on USB, what was heard and the Join form filled for the last one are let go, so that a Join typed for
// A never goes out to B with B's name on it.
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync(process.argv[2], 'utf8').replace(/^export /gm, '');
const box = () => ({hidden: false, textContent: '', disabled: false, value: '', children: [], addEventListener() {},
  replaceChildren(...kids) { this.children = kids; }, append(...kids) { this.children.push(...kids); }, focus() {}});
const els = {};
const ctx = {console, JSON, Math, Number, Array, Object, Promise, Set, Map, Date, setTimeout, out: {},
  document: {getElementById: (id) => (els[id] = els[id] || box()), createElement: () => box()}, els};
vm.createContext(ctx);
vm.runInContext(`${src}
const panel = new WifiPanel(() => ({id: 'gw-1', kind: 'gateway'}));
panel.render = () => {};
panel.sourceId = 'gw-1';
const usb = (jlink) => ({name: null, this: false, known: false, serial: null, jlink});
panel.show({plugged_in: true, networks: [{ssid: 'A-saved'}], computer: null, usb: usb('101')});
panel.near = [{ssid: 'A-only'}];
panel.asking = 'A-only';
panel.show({plugged_in: true, networks: [{ssid: 'B-saved'}], computer: null, usb: usb('102')});
out.another_board = {near: panel.near, asking: panel.asking, said: els['wifi-note'].textContent.startsWith('Another board'),
                     seen: panel.seenBoard};
panel.near = [{ssid: 'B-only'}];
panel.asking = 'B-only';
panel.show({plugged_in: true, networks: [{ssid: 'B-saved'}], computer: null, usb: usb('102')});
out.same_board = {near: panel.near.length, asking: panel.asking};
panel.show({plugged_in: false, networks: [], computer: null});
out.unplugged = {near: panel.near, asking: panel.asking, seen: panel.seenBoard};
console.log(JSON.stringify(out));
`, ctx);
