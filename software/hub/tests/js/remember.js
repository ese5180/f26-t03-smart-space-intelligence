// Takes app.js's remember() and roomChanged() alone, for tests/test_review15.py (Codex's review P2C, B-082): only
// the last opening says whether the page was read, a stale one says nothing, and the room read again is registered.
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync(process.argv[2], 'utf8');
function take(name) {
  const start = src.search(new RegExp(`^(function ${name}\\b|let ${name}\\b)`, 'm'));
  if (start < 0) throw new Error(`no ${name}`);
  const rest = src.slice(start);
  const first = rest.split('\n')[0];
  if (/^let \w+ = [^{]*;/.test(first)) return first;
  const end = rest.search(/^\}\s*$/m);
  return rest.slice(0, end + 1);
}
const ctx = {console, JSON, Promise, page: 'room', loadShape() {}, roomPage: {open: null}, out: {}};
vm.createContext(ctx);
vm.runInContext(`${['failedPage', 'openings', 'remember', 'roomChanged'].map(take).join('\n')}
async function settle() {
  for (let i = 0; i < 10; i++) await null;
}
(async () => {
  let failOld;
  remember(new Promise((resolve) => { failOld = resolve; }));
  remember(Promise.resolve(true));
  await settle();
  failOld(false);
  await settle();
  out.older_failure = failedPage;
  remember(Promise.resolve(false));
  await settle();
  out.last_failure = failedPage;
  remember(Promise.resolve(null));
  await settle();
  out.stale = failedPage;
  roomPage.open = () => Promise.resolve(false);
  roomChanged();
  await settle();
  out.room_read_again = failedPage;
})().then(() => console.log(JSON.stringify(out)));
`, ctx);
