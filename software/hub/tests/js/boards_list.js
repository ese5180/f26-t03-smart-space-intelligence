// Runs boards-card.js's BoardsCard show() against a stand-in list, for tests/test_review15.py (review C5-19,
// B-129): only "last seen" changing is put in place, and the list is not made again.
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync(process.argv[2], 'utf8')
  .replace(/^import .*$/m, 'const ask = async () => true;')
  .replace(/^export /gm, '');
const made = (tag) => ({tag, children: [], dataset: {}, className: '', textContent: '', append(...kids) { this.children.push(...kids); },
  addEventListener() {}, setAttribute() {}});
const ctx = {
  console, JSON, Math, Number, Array, Object, Promise, Set,
  CSS: {escape: (s) => s},
  list: null, empty: {hidden: false}, rebuilt: 0,
  document: {activeElement: null, getElementById: (id) => (id === 'board-list' ? ctx.list : ctx.empty),
             createElement: made},
  out: {},
};
ctx.list = {children: [], contains: () => false,
  replaceChildren(...items) { ctx.rebuilt += 1; this.children = items; },
  querySelector(selector) {
    const id = /data-board="([^"]+)"/.exec(selector)[1];
    const item = this.children.find((child) => child.dataset.board === id);
    const words = item && item.children.find((child) => child.className === 'board-words');
    return words && words.children.find((child) => child.className === 'board-when');
  }};
vm.createContext(ctx);
vm.runInContext(`${src}
const card = new BoardsCard((t) => 'at ' + t);
const board = {id: 'radar:R1', kind: 'radar', key: 'R1', name: 'Radar node 1', certified: true, owner_name: 'Gateway 1', last_ms: 1000};
card.show([board], new Set());
card.show([{...board, last_ms: 11000}], new Set());
const when = list.children[0].children.find((c) => c.className === 'board-words').children.find((c) => c.className === 'board-when');
out.last_seen_only = {rebuilt, words: when.textContent};
card.show([{...board, last_ms: 21000, name: 'Bedroom radar'}], new Set());
out.renamed = rebuilt;
console.log(JSON.stringify(out));
`, ctx);
