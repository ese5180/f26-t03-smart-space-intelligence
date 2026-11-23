// Takes app.js's useResult(), openEditor() and submitZones() alone, for tests/test_review15.py (review C5-11,
// B-080): the walls traced ask about both drafts; a draft over a layout saved again says so and asks before saving.
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync(process.argv[2], 'utf8');
function take(name) {
  const start = src.search(new RegExp(`^(async function ${name}\\b|function ${name}\\b|let ${name}\\b|const ${name}\\b)`, 'm'));
  if (start < 0) throw new Error(`no ${name}`);
  const rest = src.slice(start);
  const first = rest.split('\n')[0];
  if (/^(let|const) \w+ = [^{]*;/.test(first)) return first;
  const end = rest.search(/^\}\s*$/m);
  return rest.slice(0, end + 1);
}
const draft = (zones) => ({zones, saved: JSON.stringify(zones), get dirty() { return JSON.stringify(this.zones) !== this.saved; },
  load(zones) { this.zones = zones; this.saved = JSON.stringify(zones); }, show() {}, selectedId: null});
const ctx = {
  console, JSON, Promise, Error, draft,
  page: 'areas', pickedZone: null, ROOM_API: '/api/rooms/default', NOT_ANSWERING: 'not answering', zoneNote: '',
  editor: draft(['a']), roomPage: {editor: {shape: {walls: 1}, saved: JSON.stringify({walls: 1}), get dirty() { return JSON.stringify(this.shape) !== this.saved; }}},
  asked: [], answer: false, ask: async (question) => { ctx.asked.push(question.body); return ctx.answer; },
  posted: [], layout: null, statuses: [], serverVersion: null, held: null,
  fetch: async (url, options) => {
    if (options) {
      ctx.posted.push(JSON.parse(options.body ?? '{}'));
      const status = ctx.statuses.shift() ?? 200;
      return {ok: status === 200, status, json: async () => (status === 409
        ? {detail: {message: 'saved elsewhere', version: ctx.serverVersion}} : ctx.layout)};
    }
    if (ctx.held) return new Promise((resolve) => ctx.held.push(resolve));
    return {ok: true, json: async () => ctx.layout};
  },
  notes: [], loadLayouts: async (note) => { ctx.notes.push(note); },
  renderZoneForm() {}, remember() {}, draftProblem: () => null, saved: [], saveZones: async () => { ctx.saved.push(true); },
  toast() {}, endDrill: async () => {}, location: {hash: ''}, $: () => ({textContent: ''}),
  out: {},
};
vm.createContext(ctx);
vm.runInContext(`${['draftFrom', 'latestLayout', 'layoutReads', 'CHANGED_ELSEWHERE', 'SAVE_ASKS', 'BEGUN_UNREAD',
  'BEGUN_BEFORE_READ', 'STILL_READING', 'useResult', 'openEditor', 'submitZones',
  'layoutHeard'].map(take).join('\n')}
(async () => {
  // the walls traced, an Areas draft and none on Room: asked about the Areas page's, and declined, nothing used
  editor.zones = ['a', 'b'];
  await useResult('/api/drills/trace/use', 'room');
  out.trace_declined = {asked: asked.slice(), posted: posted.length};
  answer = true;
  asked.length = 0;
  await useResult('/api/drills/trace/use', 'room');
  out.trace_used = {asked: asked.length, posted: posted.length, areas_dirty: editor.dirty, room_dirty: roomPage.editor.dirty};
  // the Areas editor began from v3 and holds a draft; v4 saved elsewhere: the draft stays, and says so
  layout = {version: 3, zones: ['a']};
  editor = draft(['a']);
  await openEditor();
  editor.zones = ['a', 'mine'];
  layout = {version: 4, zones: ['theirs']};
  await openEditor();
  out.draft_kept = {zones: editor.zones, note: notes.at(-1) === CHANGED_ELSEWHERE};
  // saving it asks first; declined, nothing saved
  answer = false;
  asked.length = 0;
  await submitZones();
  out.save_asked = {asked: asked.length, saved: saved.length};
  // with no draft, the newer layout is taken
  editor = draft(['a']);
  await openEditor();
  out.clean_taken = {zones: editor.zones, from: draftFrom};
  // two reads, the later (v4) answered first and the clash said; the older (v3) after it: the clash stays
  editor = draft(['a']);
  layout = {version: 3, zones: ['a']};
  await openEditor();
  editor.zones = ['a', 'mine'];
  held = [];
  const older = openEditor();
  const newer = openEditor();
  const [first, second] = held.splice(0);
  held = null;
  second({ok: true, json: async () => ({version: 4, zones: ['theirs']})});
  await newer;
  first({ok: true, json: async () => ({version: 3, zones: ['a']})});
  out.crossed_reads = {older: await older, latest: latestLayout, note: notes.at(-1) === CHANGED_ELSEWHERE};
  // a newer version stated by the Hub (a state after being away): heard, and a save asks
  latestLayout = 4;
  draftFrom = 4;
  layout = {version: 5, zones: ['newest']};   // what the Hub has now, read again on hearing of it
  layoutHeard(5);
  answer = false;
  asked.length = 0;
  posted.length = 0;
  await submitZones();
  out.stated = {latest: latestLayout, asked: asked.length, posted: posted.length};
  // the page knew of nothing newer, the Hub did (v6): refused (409) with its version, asked, declined, nothing saved
  latestLayout = 5;
  draftFrom = 5;
  statuses = [409];
  serverVersion = 6;
  asked.length = 0;
  posted.length = 0;
  await submitZones();
  out.refused = {sent_base: posted[0]?.base_version ?? null, asked: asked.length, posted: posted.length,
                 note: zoneNote === CHANGED_ELSEWHERE};
  // and agreed, the page knowing v6 from the refusal: asked once, sent over v6, the version asked about, not over none
  answer = true;
  statuses = [200];
  asked.length = 0;
  posted.length = 0;
  await submitZones();
  out.replaced = {asked: asked.length, bases: posted.map((p) => p.base_version ?? null)};
  // asked over v6, and v7 saved while the question was open: refused again, asked again, saved over v7 (Codex's P2F)
  latestLayout = 6;
  draftFrom = 5;
  statuses = [409, 200];
  serverVersion = 7;
  asked.length = 0;
  posted.length = 0;
  await submitZones();
  out.while_asked = {asked: asked.length, bases: posted.map((p) => p.base_version ?? null)};
  // saved again elsewhere at every turn: three questions in all, the first counted, and no fourth (Codex's P2G)
  latestLayout = 8;
  draftFrom = 5;
  statuses = [409, 409, 409];
  serverVersion = 9;
  answer = true;
  asked.length = 0;
  posted.length = 0;
  await submitZones();
  out.capped = {asked: asked.length, posted: posted.length, note: zoneNote === CHANGED_ELSEWHERE};
  // nothing read yet: not saved, said so, read again (Codex's review P2G)
  draftFrom = null;
  statuses = [];
  asked.length = 0;
  posted.length = 0;
  await submitZones();
  out.unread_save = {posted: posted.length, note: zoneNote === STILL_READING};
  // a draft begun before the first read: taken as from none, so saving asks, over the version read
  editor = draft([]);
  editor.zones = ['one'];
  draftFrom = null;
  layout = {version: 3, zones: ['a', 'b']};
  await openEditor();
  const begun = {from: draftFrom === BEGUN_UNREAD, zones: editor.zones, note: notes.at(-1) === BEGUN_BEFORE_READ};
  answer = false;
  asked.length = 0;
  posted.length = 0;
  await submitZones();
  out.begun_unread = {...begun, asked: asked.length, posted: posted.length};
})().then(() => console.log(JSON.stringify(out)));
`, ctx);
