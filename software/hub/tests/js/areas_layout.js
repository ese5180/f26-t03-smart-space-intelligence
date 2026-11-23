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
  posted: [], layout: null,
  fetch: async (url, options) => {
    if (options) ctx.posted.push(url);
    return {ok: true, json: async () => ctx.layout};
  },
  notes: [], loadLayouts: async (note) => { ctx.notes.push(note); },
  renderZoneForm() {}, remember() {}, draftProblem: () => null, saved: [], saveZones: async () => { ctx.saved.push(true); },
  toast() {}, endDrill: async () => {}, location: {hash: ''}, $: () => ({textContent: ''}),
  out: {},
};
vm.createContext(ctx);
vm.runInContext(`${['draftFrom', 'latestLayout', 'CHANGED_ELSEWHERE', 'useResult', 'openEditor', 'submitZones'].map(take).join('\n')}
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
})().then(() => console.log(JSON.stringify(out)));
`, ctx);
