// Runs app.js's own loadEvents and addEvent against a stand-in page and store, for tests/test_care_words.py (review
// 19B, B-077): Show earlier five times from the first page, then events as they happen, then Show latest.
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync(process.argv[2], 'utf8');

function take(name) {
  const start = src.search(new RegExp(`^(async function ${name}\\b|function ${name}\\b|const ${name}\\b|let ${name}\\b)`, 'm'));
  if (start < 0) throw new Error(`no ${name}`);
  const rest = src.slice(start);
  const first = rest.split('\n')[0];
  if (/^(let|const) \w+ = [^{]*;/.test(first)) return first;
  const end = rest.search(/^\}[;]?\s*$/m);
  return rest.slice(0, end + rest.slice(end).indexOf('\n'));
}

const parts = ['events', 'eventsBehind', 'eventsAsked', 'eventsOf', 'eventsPaged', 'eventsCaught', 'EVENTS_PAGE', 'EVENTS_KEPT', 'loadEvents', 'addEvent', 'selectSource', 'keepForLatest', 'selects'].filter((p) =>
  new RegExp(`^(async function|function|const|let) ${p}\\b`, 'm').test(src));
const els = {};
const el = (id) => (els[id] ??= {id, hidden: true, value: 'all', children: [], prepend(row) { this.children.unshift(row); },
  get lastElementChild() { const body = this; return {remove: () => body.children.pop()}; }});
const NEWEST = 5000;
const ctx = {
  console, JSON, URLSearchParams, Math, Array,
  $: el, selected: 'gw-1', page: 'history', rendered: [], out: [],
  renderEvents() { ctx.rendered.push(vm.runInContext('events.length', ctx)); },
  eventRow: (entry) => entry,
  fetch: async (url) => {
    const query = new URLSearchParams(url.split('?')[1]);
    const alerts = query.get('group') === 'alert';   // that group: ids 1..1200, the rest are areas
    const before = Number(query.get('before_id') ?? (alerts ? 1201 : NEWEST + 1));
    const limit = Number(query.get('limit'));
    const rows = [];
    for (let id = Math.max(1, before - limit); id < before; id++) {
      rows.push({id, kind: alerts ? 'care.alert' : 'zone.entered', t_ms: id});
    }
    const reply = ctx.failing ? {ok: false, json: async () => ({})} : {ok: true, json: async () => rows};
    if (!ctx.holding) return reply;
    return new Promise((resolve) => ctx.pending.push(() => resolve(reply)));   // answered when the test says
  },
  holding: false, pending: [], failing: false,
  // what selectSource does besides History
  stage: {clear() {}}, timeline: [], rate: [], RATE_SECONDS: 60, render() {}, loadRecordings() {}, loadHistory() {},
  loadDevices() {}, loadAlerts() {}, loadTimeline: () => ctx.timelineHeld ?? Promise.resolve(), timelineHeld: null,
  clearAlerts() {}, alertsAsked: 0,
};
vm.createContext(ctx);
vm.runInContext(`${parts.map(take).join('\n')}
async function settle() {
  for (let i = 0; i < 30; i++) await null;
}
(async () => {
  await loadEvents(false);
  for (let i = 0; i < 5; i++) await loadEvents(true);
  out.push({after_earlier: events.length, behind: eventsBehind, latest_shown: !$('events-latest').hidden,
            oldest: events[0].id, newest: events.at(-1).id});
  addEvent({id: ${NEWEST} + 1, kind: 'zone.entered', t_ms: 1});
  out.push({after_live: events.length, rows: $('event-rows').children.length});
  await loadEvents(false);
  out.push({after_latest: events.length, behind: eventsBehind, newest: events.at(-1).id});
  for (let n = 0; n < 1200; n++) addEvent({id: ${NEWEST} + 2 + n, kind: 'zone.entered', t_ms: 1});
  out.push({after_many_live: events.length, rows: $('event-rows').children.length});
  // Show latest with more than EVENTS_KEPT after its page: the newest kept, the oldest for Show earlier
  // (review 28C). The stand-in store ends at ${NEWEST}; what came over the socket is not in it.
  await loadEvents(false);
  const over_latest = {count: events.length, newest: events.at(-1).id, behind: eventsBehind,
                       earlier_shown: !$('events-earlier').hidden};
  // Show earlier and then Show latest, the latest answered first (review 22C)
  for (let i = 0; i < 5; i++) await loadEvents(true);
  holding = true;
  const earlier = loadEvents(true);
  const latest = loadEvents(false);
  pending[1]();
  await latest;
  pending[0]();
  await earlier;
  out.push({crossed: events.length, behind: eventsBehind, oldest: events[0].id, newest: events.at(-1).id, over_latest});
  // another group asked for: an alarm while its first page is coming goes in, and Show earlier then asks nothing
  // (review 24C)
  holding = false;
  $('event-filter').value = 'all';
  await loadEvents(false);
  for (let i = 0; i < 5; i++) await loadEvents(true);
  holding = true;
  pending.length = 0;
  $('event-filter').value = 'alert';
  const first = loadEvents(false);
  addEvent({id: ${NEWEST} + 1, kind: 'care.alert', t_ms: 1});   // over the socket, meanwhile
  const asked = pending.length;
  await loadEvents(true);                                       // Show earlier, meanwhile
  const asked_earlier = pending.length - asked;
  pending[0]();
  await first;
  out.push({waiting: {asked_earlier, kept_alarm: events.some((e) => e.id === ${NEWEST} + 1), behind: eventsBehind,
                      newest: events.at(-1).id, count: events.length}});
  // in one group, behind, then Show latest: an alarm while it comes goes in (review 25C)
  holding = false;
  await loadEvents(false);
  for (let i = 0; i < 5; i++) await loadEvents(true);
  const behind_before = eventsBehind;
  holding = true;
  pending.length = 0;
  const latest_again = loadEvents(false);
  addEvent({id: ${NEWEST} + 2, kind: 'care.alert', t_ms: 1});
  pending[0]();
  await latest_again;
  out.push({same_group: {behind_before, kept_alarm: events.some((e) => e.id === ${NEWEST} + 2), behind: eventsBehind}});
  // behind, Show latest fails: still behind, and what came meanwhile is not put after the old page (review 26C)
  holding = false;
  await loadEvents(false);
  for (let i = 0; i < 5; i++) await loadEvents(true);
  const oldest_before = events[0].id, newest_before = events.at(-1).id;
  holding = true;
  failing = true;
  pending.length = 0;
  const failed = loadEvents(false);
  addEvent({id: ${NEWEST} + 3, kind: 'care.alert', t_ms: 1});
  pending[0]();
  await failed;
  failing = false;
  addEvent({id: ${NEWEST} + 4, kind: 'care.alert', t_ms: 1});
  out.push({failed_latest: {behind: eventsBehind, latest_shown: !$('events-latest').hidden,
                            unchanged: events[0].id === oldest_before && events.at(-1).id === newest_before}});
  // behind in one room, Show latest asked, that room's alarm meanwhile, then another room, its page answered first:
  // none of the last room's in its list (review 27C)
  holding = false;
  await loadEvents(false);
  for (let i = 0; i < 5; i++) await loadEvents(true);
  const behind_room = eventsBehind;
  holding = true;
  pending.length = 0;
  const old_room = loadEvents(false);
  addEvent({id: 10001, kind: 'care.alert', t_ms: 1, gateway: 'gw-1'});
  await selectSource('gw-2');
  await settle();
  const asked_rooms = pending.length;
  pending[1]();
  await settle();
  pending[0]();
  await old_room;
  await settle();
  out.push({other_room: {behind_room, asked_rooms, has_other: events.some((e) => e.id === 10001),
                         newest: events.at(-1).id, count: events.length}});
  selected = 'gw-1';
  // behind, Show latest twice in the same room and group, an alarm not yet in the store between, the second answered
  // first: the alarm stays (review 28C)
  holding = false;
  await loadEvents(false);
  for (let i = 0; i < 5; i++) await loadEvents(true);
  const behind_twice = eventsBehind;
  holding = true;
  pending.length = 0;
  const once = loadEvents(false);
  addEvent({id: 1301, kind: 'care.alert', t_ms: 1, gateway: 'gw-1'});
  const twice = loadEvents(false);
  pending[1]();
  await twice;
  pending[0]();
  await once;
  out.push({twice: {behind_twice, kept_alarm: events.some((e) => e.id === 1301), newest: events.at(-1).id,
                    behind: eventsBehind}});
  // behind, an alarm not yet in the store while nothing is asked for, and a Show latest that fails first: the one
  // after has it
  holding = false;
  for (let i = 0; i < 5; i++) await loadEvents(true);
  const behind_quiet = eventsBehind;
  addEvent({id: 1302, kind: 'care.alert', t_ms: 1, gateway: 'gw-1'});
  failing = true;
  await loadEvents(false);
  failing = false;
  const after_failing = events.some((e) => e.id === 1302);
  await loadEvents(false);
  out.push({quiet: {behind_quiet, after_failing, kept_alarm: events.some((e) => e.id === 1302), newest: events.at(-1).id}});
  // the latest page and one alarm not yet in the store, 201; Show earlier four times, one over EVENTS_KEPT: that alarm
  // is the one pushed off, and Show latest brings it back (review 29C)
  $('event-filter').value = 'all';
  await loadEvents(false);
  $('event-filter').value = 'alert';
  await loadEvents(false);
  addEvent({id: 1311, kind: 'care.alert', t_ms: 1, gateway: 'gw-1'});
  const before_earlier = events.length;
  for (let i = 0; i < 4; i++) await loadEvents(true);
  const pushed_off = {count: events.length, behind: eventsBehind, has_it: events.some((e) => e.id === 1311)};
  addEvent({id: 1312, kind: 'care.alert', t_ms: 1, gateway: 'gw-1'});
  await loadEvents(false);
  out.push({trimmed: {before_earlier, pushed_off, kept: [1311, 1312].filter((id) => events.some((e) => e.id === id)),
                      newest: events.at(-1).id, behind: eventsBehind}});
  // to another room: its alarm while the timeline is read, before its first page is asked for, and another while that
  // page is coming; both stay, and nothing of the last room's (review 30C)
  // (History is asked for at once, beside the timeline, not after it: review of P3S)
  let release;
  timelineHeld = new Promise((resolve) => { release = resolve; });
  addEvent({id: 1320, kind: 'care.alert', t_ms: 1, gateway: 'gw-1'});   // the last room's, before it goes
  holding = true;
  pending.length = 0;
  const moving = selectSource('gw-2');
  await settle();
  addEvent({id: 1341, kind: 'care.alert', t_ms: 1, gateway: 'gw-2'});
  release();
  await moving;
  await settle();
  const asked_page = pending.length;
  addEvent({id: 1342, kind: 'care.alert', t_ms: 1, gateway: 'gw-2'});
  pending[0]();
  await settle();
  holding = false;
  timelineHeld = null;
  out.push({arrived: {asked_page, kept: [1320, 1341, 1342].filter((id) => events.some((e) => e.id === id)),
                      newest: events.at(-1).id, count: events.length}});
  await selectSource('gw-1');
  await settle();
  // behind in gw-1, an alarm not yet in the store kept for Show latest; gw-1 chosen again: its list is kept, and the
  // latest page with the alarm comes (review 31C)
  for (let i = 0; i < 5; i++) await loadEvents(true);
  const behind_again = eventsBehind;
  addEvent({id: 1351, kind: 'care.alert', t_ms: 1, gateway: 'gw-1'});
  await selectSource('gw-1');
  await settle();
  out.push({chosen_again: {behind_again, kept: events.some((e) => e.id === 1351), newest: events.at(-1).id, behind: eventsBehind}});
  // Show earlier in gw-1, its answer held; to gw-2 and back to gw-1, both still reading the timeline; then that old
  // answer: not taken into the new list (review 31C)
  holding = true;
  pending.length = 0;
  const old_earlier = loadEvents(true);
  timelineHeld = new Promise((resolve) => { release = resolve; });
  const to_two = selectSource('gw-2');
  const back = selectSource('gw-1');
  await settle();
  addEvent({id: 1352, kind: 'care.alert', t_ms: 1, gateway: 'gw-1'});
  pending[0]();
  await old_earlier;
  const after_old = {count: events.length, paged: eventsPaged, oldest: events[0]?.id ?? null};
  release();
  await to_two;
  await back;
  await settle();
  const asked_after = pending.length;   // the earlier page, gw-2's first and gw-1's: each asked for at once (P3S)
  pending[1]();   // gw-2's, answered late: not taken
  await settle();
  pending.at(-1)();
  await settle();
  holding = false;
  timelineHeld = null;
  out.push({back_again: {after_old, asked_after, newest: events.at(-1).id, oldest: events[0].id, count: events.length}});
  holding = false;
  $('event-filter').value = 'all';
  // Show earlier in Everything, then another group: its own list, and a new alarm still goes in (review 23C)
  holding = false;
  await loadEvents(false);
  for (let i = 0; i < 5; i++) await loadEvents(true);
  $('event-filter').value = 'alert';
  await loadEvents(false);
  const kinds = new Set(events.map((e) => e.kind));
  addEvent({id: ${NEWEST} + 9999, kind: 'care.alert', t_ms: 1});
  out.push({group: events.length, kinds: [...kinds], behind: eventsBehind, newest: events.at(-1).id});
})().then(() => console.log(JSON.stringify(out)));
`, ctx);
