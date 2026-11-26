// Runs settings-page.js's SettingsPage against stand-in fields and a stand-in Hub that answers each save when told,
// for tests/test_care_words.py (reviews 19B, 22C and 23C, B-081).
const fs = require('fs');
const vm = require('vm');
const assert = require('node:assert/strict');
const src = fs.readFileSync(process.argv[2], 'utf8')
  .replace(/^import .*$/m, 'const confirmSafety = async () => true;')
  .replace(/^export /gm, '');

const fields = {};
const field = (id) => (fields[id] ??= {id, value: '', checked: false, addEventListener() {}, closest: () => null,
  after() {}, nextElementSibling: null, dataset: {}, textContent: '', disabled: false, placeholder: '', hidden: false});
// the headers of an answer: the Hub's number of the change and its run, when given
const said = (version, run) => ({get: (name) => (name === 'X-Settings-Version' && version !== null ? String(version)
  : name === 'X-Hub-Run' && run !== null ? run : null)});
const ctx = {
  assert, console, JSON, Math, Number, Array, Object, Promise,
  document: {getElementById: field, activeElement: null, createElement: () => field(`made-${Math.random()}`)},
  calls: [],   // each save: what it sent, and how to answer it
  gets: [],    // each read, and how to answer it
  fetch: (url, options) => new Promise((resolve) => options === undefined ? ctx.gets.push({url,
    answer: (values, version = null, run = null) => resolve({ok: true, json: async () => values, headers: said(version, run)}),
    fail: () => resolve({ok: false, json: async () => ({detail: 'busy'}), headers: said(null, null)})}) : ctx.calls.push({
    sent: JSON.parse(options.body),
    refuse: () => resolve({ok: false, json: async () => ({detail: [{msg: 'Value error, no'}]})}),
    accept: (values, version = null, run = null) => resolve({ok: true, json: async () => values, headers: said(version, run)}),
  })),
  out: {},
};
vm.createContext(ctx);
vm.runInContext(`${src}
function fresh() {
  const page = new SettingsPage(() => {});
  const values = {notify: {}};   // every field the page fills, as the Hub sends them
  for (const [, path, type] of FIELDS) {
    const keys = path.split('.');
    let at = values;
    for (const key of keys.slice(0, -1)) at = (at[key] ??= {});
    at[keys[keys.length - 1]] = type === 'check' ? false : type === 'text' ? '' : 60;
  }
  values.room_name = 'Room 1';
  values.rest.night_from = '21:00';
  page.values = values;
  page.errorNow = {};
  const shown = page.fieldError.bind(page);
  page.fieldError = (f, text) => { page.errorNow[f.id] = text; shown(f, text); };
  calls.length = 0;
  gets.length = 0;
  document.activeElement = null;
  return page;
}
const snapshot = (page, from) => ({...page.values, rest: {...page.values.rest, night_from: from}});
async function settle() {
  for (let i = 0; i < 10; i++) await null;
}
(async () => {
  const room = document.getElementById('set-room-name');
  const from = document.getElementById('set-rest-from');

  // another field typed in when a refusal comes back late
  let page = fresh();
  room.value = 'Room 1!!';
  const saving = page.change(room, 'room_name', 'text');
  await settle();
  document.activeElement = from;
  from.value = '22:4';
  calls[0].refuse();
  await saving;
  out.other_field = {room: room.value, from: from.value};

  // the same field typed in again while its first value is being refused
  page = fresh();
  from.value = '23:00';
  const again = page.change(from, 'rest.night_from', 'text');
  await settle();
  from.value = '22:4';
  calls[0].refuse();
  await again;
  out.same_field = from.value;

  // two saves of one field: the second goes once the first is answered, so the Hub has them in that order
  // (reviews 23C and 24C)
  page = fresh();
  from.value = '22:00';
  const first = page.change(from, 'rest.night_from', 'text');
  await settle();
  from.value = '23:00';
  const second = page.change(from, 'rest.night_from', 'text');
  await settle();
  const before_first_answered = calls.length;
  calls[0].accept(snapshot(page, '22:00'));
  await first;
  await settle();
  calls[1].accept(snapshot(page, '23:00'));
  await second;
  out.in_turn = {in_the_air: before_first_answered, sent: calls.map((c) => c.sent.rest.night_from),
                 shown: from.value, kept: page.shownValues().rest.night_from};

  // an earlier value refused, the later one saved after it
  page = fresh();
  from.value = '22:99';
  const bad = page.change(from, 'rest.night_from', 'text');
  await settle();
  from.value = '23:30';
  const good = page.change(from, 'rest.night_from', 'text');
  await settle();
  calls[0].refuse();
  await bad;
  await settle();
  calls[1].accept(snapshot(page, '23:30'));
  await good;
  out.refused_then_saved = {shown: from.value, error: page.errorNow['set-rest-from'] ?? ''};

  // what a queued save sends is what the field said when it changed, not what is being typed when its turn comes
  // (review 25C)
  page = fresh();
  from.value = '22:00';
  const one = page.change(from, 'rest.night_from', 'text');
  await settle();
  from.value = '23:00';
  const two = page.change(from, 'rest.night_from', 'text');   // given, and queued
  await settle();
  document.activeElement = from;
  from.value = '20:00';                                         // typed in again, not given
  calls[0].accept(snapshot(page, '22:00'));
  await one;
  await settle();
  calls[1].accept(snapshot(page, '23:00'));
  await two;
  out.queued_value = {sent: calls.map((c) => c.sent.rest.night_from), shown: from.value};

  // two fields saved at once, kept by the Hub the other way round, each answer numbered by it (review 26C)
  page = fresh();
  page.version = 0;
  document.activeElement = null;
  room.value = 'East wing';
  const named = page.change(room, 'room_name', 'text');
  from.value = '23:00';
  const timed = page.change(from, 'rest.night_from', 'text');
  await settle();
  const base = page.values;
  calls[1].accept({...base, rest: {...base.rest, night_from: '23:00'}}, 1);            // kept first, answered first
  await timed;
  calls[0].accept({...base, room_name: 'East wing', rest: {...base.rest, night_from: '23:00'}}, 2);   // kept after
  await named;
  const each = {room: page.shownValues().room_name, from: page.shownValues().rest.night_from};   // each field as saved
  gets[1].answer({...base, room_name: 'East wing', rest: {...base.rest, night_from: '23:00'}});   // read after both
  await settle();
  gets[0].answer({...base, rest: {...base.rest, night_from: '23:00'}});   // read after the first, come late
  await settle();
  out.two_fields = {each, room: page.shownValues().room_name, from: page.shownValues().rest.night_from};

  // opened again: the settings read (v0), then a save answered (v1) while the radar's height is still to come, then
  // the height: the older read is not put back over the save (review 27C)
  page = fresh();
  gets.length = 0;
  const opening = page.open();
  await settle();
  const before = page.values;
  gets.find((g) => g.url === API).answer({...before, room_name: 'Demo room'}, 0);
  await settle();
  room.value = 'East wing';
  const renamed = page.change(room, 'room_name', 'text');
  await settle();
  calls[0].accept({...before, room_name: 'East wing'}, 1);
  await renamed;
  gets.find((g) => g.url === HEIGHT_API).answer({height: 2, unit: 'm', entered: true});
  await opening;
  out.reopened = {room: page.shownValues().room_name, field: room.value};
  // and opened with nothing saved meanwhile: what the Hub has now is taken, at the same number too
  gets.length = 0;
  const reopening = page.open();
  await settle();
  gets.find((g) => g.url === API).answer({...before, room_name: 'West wing'}, 1);
  gets.find((g) => g.url === HEIGHT_API).answer({height: 2, unit: 'm', entered: true});
  await reopening;
  out.reopened_quiet = {room: page.shownValues().room_name, field: room.value};

  // the Hub started again, its clock put back: its numbers below the last run's, its answers newer all the same, and a
  // late answer of the last run older whatever its number (review 28C)
  page = fresh();
  gets.length = 0;
  const first_run = page.open();
  await settle();
  gets.find((g) => g.url === API).answer({...before, room_name: 'Old live value'}, 1800000000001, '1');
  gets.find((g) => g.url === HEIGHT_API).answer({height: 2, unit: 'm', entered: true});
  await first_run;
  from.value = '23:00';
  const late = page.change(from, 'rest.night_from', 'text');   // sent to the last run, answered late
  room.value = 'New saved value';
  const restarted = page.change(room, 'room_name', 'text');
  await settle();
  calls[1].accept({...before, room_name: 'New saved value'}, 1799999940001, '2');
  await restarted;
  calls[0].accept({...before, room_name: 'Old live value', rest: {...before.rest, night_from: '23:00'}}, 1800000000002, '1');
  await late;
  const after_late = page.shownValues().room_name;
  gets.at(-1).answer({...before, room_name: 'New saved value'});   // the read after the last save: the Hub running now
  await settle();
  gets.at(-2).answer({...before, room_name: 'Old live value'});
  await settle();
  out.restarted = {after_late, room: page.shownValues().room_name, from: page.shownValues().rest.night_from};

  // with no numbers: a save shown while the settings were being read keeps them off (review 28C)
  page = fresh();
  gets.length = 0;
  room.value = 'East wing';
  const unnumbered = page.change(room, 'room_name', 'text');
  await settle();
  const reading = page.open();
  await settle();
  calls[0].accept({...before, room_name: 'East wing'});
  await unnumbered;
  gets.find((g) => g.url === API).answer({...before, room_name: 'Demo room'});
  await settle();
  gets.find((g) => g.url === HEIGHT_API).answer({height: 2, unit: 'm', entered: true});
  await reading;
  out.unnumbered = {room: page.shownValues().room_name, field: room.value};

  // opened, the Hub started again before the radar's height came, opened again and shown; then the first one's
  // height, late; then a save on the running Hub (review 29C)
  page = fresh();
  gets.length = 0;
  const opened_first = page.open();
  await settle();
  gets[0].answer({...before, room_name: 'Room from A'}, 4, '1');
  await settle();
  const opened_again = page.open();
  await settle();
  gets[2].answer({...before, room_name: 'Live room from B'}, 0, '2');
  gets[3].answer({height: 2, unit: 'm', entered: true});
  await opened_again;
  gets[1].answer({height: 3, unit: 'm', entered: true});
  await opened_first;
  const shown_after_late = page.shownValues().room_name;
  room.value = 'Confirmed on B';
  const confirmed = page.change(room, 'room_name', 'text');
  await settle();
  calls[0].accept({...before, room_name: 'Confirmed on B'}, 1, '2');
  await confirmed;
  out.overlapped = {after_late: shown_after_late, room: page.shownValues().room_name, height: page.radar.height};

  // the run's number could not be kept: run B and then run C both numbered 2, each with its own name. B's settings
  // shown at v4; a save to B still to be answered; C started, a save on it (v1), then B's late answer, then opened
  // again (review 30C)
  page = fresh();
  gets.length = 0;
  const b_open = page.open();
  await settle();
  gets[0].answer({...before, room_name: 'B value 4'}, 4, '2-b');
  gets[1].answer({height: 2, unit: 'm', entered: true});
  await b_open;
  from.value = '23:00';
  const late_b = page.change(from, 'rest.night_from', 'text');   // asked of B
  room.value = 'C saved value';
  const c_save = page.change(room, 'room_name', 'text');         // asked of C, B gone
  await settle();
  calls[1].accept({...before, room_name: 'C saved value'}, 1, '2-c');
  await c_save;
  calls[0].accept({...before, room_name: 'B value 4', rest: {...before.rest, night_from: '23:00'}}, 5, '2-b');
  await late_b;
  gets.length = 0;
  const c_open = page.open();
  await settle();
  gets[0].answer({...before, room_name: 'C saved value'}, 1, '2-c');
  gets[1].answer({height: 2, unit: 'm', entered: true});
  await c_open;
  out.same_number = {room: page.shownValues().room_name, field: room.value};

  // a save sent first and kept by the Hub running now; a read sent after it, answered by the one before (as one
  // under the same number did), the radar's height still to come; the save's answer, then the height (review 31C)
  page = fresh();
  room.value = 'C saved value';
  const c_first = page.change(room, 'room_name', 'text');
  await settle();
  const b_read = page.open();
  await settle();
  gets[0].answer({...before, room_name: 'B value 4'}, 4, '2-b');
  await settle();
  calls[0].accept({...before, room_name: 'C saved value'}, 1, '2-c');
  await c_first;
  gets[1].answer({height: 2, unit: 'm', entered: true});
  await b_read;
  const before_read = page.shownValues().room_name;
  gets[2].answer({...before, room_name: 'C saved value'}, 1, '2-c');
  await settle();
  out.interleaved = {before_read, room: page.shownValues().room_name, field: room.value};

  // the first time the page is shown: the settings read (21:00), the radar's height still to come; the night's start
  // saved as 23:00 meanwhile; then the height, then the read after the save fails (review 32C)
  page = fresh();
  page.values = undefined;
  const first_open = page.open();
  await settle();
  gets[0].answer({...before, rest: {...before.rest, night_from: '21:00'}});
  await settle();
  from.value = '23:00';
  const early = page.change(from, 'rest.night_from', 'text');
  await settle();
  calls[0].accept({...before, rest: {...before.rest, night_from: '23:00'}});
  await early;
  const said_then = document.getElementById('set-status').textContent;
  gets[1].answer({height: 2, unit: 'm', entered: true});
  await first_open;
  gets[2].fail();
  await settle();
  out.first_load = {said: said_then, field: from.value, shown: page.shownValues().rest.night_from};

  // another tab saved the room's name after this one's save was sent; this one read it (the other tab's), then its
  // own save's answer came, late; then the read after it fails, or brings what the Hub has (review 32C)
  for (const reread of ['fails', 'answers']) {
    page = fresh();
    room.value = 'Value from first tab';
    const mine = page.change(room, 'room_name', 'text');
    await settle();
    page.refresh();
    await settle();
    gets[0].answer({...before, room_name: 'Value from other tab'});
    await settle();
    calls[0].accept({...before, room_name: 'Value from first tab'});
    await mine;
    if (reread === 'fails') gets[1].fail();
    else gets[1].answer({...before, room_name: 'Value from other tab'});
    await settle();
    out['late_' + reread] = {shown: page.shownValues().room_name, field: room.value};
  }

  // the night's start saved first, its request held at the Hub; the room's name saved and read again, the read
  // answered before the first save was had (still 21:00); then that save, then the read after it fails. The same with
  // the other way round: a save's answer older, by the Hub's count, than a read shown (reviews 33C and 32C).
  page = fresh();
  from.value = '23:00';
  const held_from = page.change(from, 'rest.night_from', 'text');
  room.value = 'East wing';
  const quick_room = page.change(room, 'room_name', 'text');
  await settle();
  calls[1].accept({...before, room_name: 'East wing'}, 1, 't');
  await quick_room;
  gets[0].answer({...before, room_name: 'East wing'}, 1, 't');
  await settle();
  const between = page.shownValues().rest.night_from;
  calls[0].accept({...before, room_name: 'East wing', rest: {...before.rest, night_from: '23:00'}}, 2, 't');
  await held_from;
  const said_after = document.getElementById('set-status').textContent;
  gets[1].fail();
  await settle();
  out.overtaken = {between, said: said_after, field: from.value, shown: page.shownValues().rest.night_from,
                   room: page.shownValues().room_name};
  page = fresh();
  room.value = 'Value from first tab';
  const counted_late = page.change(room, 'room_name', 'text');
  await settle();
  page.refresh();
  await settle();
  gets[0].answer({...before, room_name: 'Value from other tab'}, 2, 't');
  await settle();
  calls[0].accept({...before, room_name: 'Value from first tab'}, 1, 't');
  await counted_late;
  gets[1].fail();
  await settle();
  out.counted_late = {shown: page.shownValues().room_name, field: room.value};

  // The nightly start was sent first but reaches the new run only after the other field and its read
  // have completed on the old run. Keep the acknowledged field even if a later read supersedes a failed reread.
  page = fresh();
  const start = page.refresh();
  await settle();
  gets[0].answer({...before, room_name: 'Room from A'}, 0, 'a');
  await start;
  from.value = '23:00';
  const before_restart = page.change(from, 'rest.night_from', 'text');
  room.value = 'East wing';
  const last_on_old = page.change(room, 'room_name', 'text');
  await settle();
  const old_room = {...before, room_name: 'East wing'};
  calls[1].accept(old_room, 1, 'a');
  await last_on_old;
  gets[1].answer(old_room, 1, 'a');
  await settle();
  const saved_on_new = {...old_room, rest: {...before.rest, night_from: '23:00'}};
  calls[0].accept(saved_on_new, 1, 'b');
  await before_restart;
  const confirming = page.refresh();
  await settle();
  gets[2].fail();   // the obsolete reread
  gets[3].fail();   // the newer reread also cannot confirm the current value
  await confirming;
  assert.equal(from.value, '23:00', 'the older read must not undo a cross-restart save');
  assert.equal(page.shownValues().rest.night_from, '23:00');
  assert.equal(page.shownValues().room_name, 'East wing', 'only the saved field overlays the older read');
  assert.equal(document.getElementById('set-status').textContent, SAVED_UNSURE);
  const recovered = page.refresh();
  await settle();
  gets[4].answer({...old_room, rest: {...before.rest, night_from: '22:30'}}, 2, 'b');
  await recovered;
  assert.equal(from.value, '22:30', 'the fresh reread may report a later change on the new run');
  assert.equal(document.getElementById('set-status').textContent, '');

  // Reverse order: a save made by the run known at dispatch arrives after a read from the new run.
  // A failed reread must leave the confirmed data from the new run in place.
  page = fresh();
  const original_run = page.refresh();
  await settle();
  gets[0].answer({...before, room_name: 'Room from A'}, 1, 'a');
  await original_run;
  room.value = 'Old save';
  const old_save = page.change(room, 'room_name', 'text');
  await settle();
  const next_run = page.refresh();
  await settle();
  gets[1].answer({...before, room_name: 'Room from B'}, 1, 'b');
  await next_run;
  calls[0].accept({...before, room_name: 'Old save'}, 2, 'a');
  await old_save;
  gets[2].fail();
  await settle();
  assert.equal(room.value, 'Room from B');
  assert.equal(page.shownValues().room_name, 'Room from B');

  // the Hub started again while a save was out, a read the old run answered shown, and the read after the save
  // failing: 'Saved.' says the field may not show it, and the reload that does (review 34C, B-160)
  page = fresh();
  gets.length = 0;
  const run_one = page.open();
  await settle();
  gets.find((g) => g.url === API).answer({...before, room_name: 'Old room'}, 5, '1');
  gets.find((g) => g.url === HEIGHT_API).answer({height: 2, unit: 'm', entered: true});
  await run_one;
  room.value = 'New room';
  const across = page.change(room, 'room_name', 'text');
  await settle();
  page.refresh();                                                      // asked after the save was sent...
  await settle();
  gets.at(-1).answer({...before, room_name: 'Old room'}, 5, '1');      // ...answered by the old run, before it had it
  await settle();
  calls.at(-1).accept({...before, room_name: 'New room'}, 1, '2');     // the save, by the Hub started again
  await settle();
  gets.at(-1).fail();                                                  // and the read after it fails
  await across;
  await settle();
  out.across_runs = {said: document.getElementById('set-status').textContent};
  // an opening by the old run answered late, its radar's height last: the warning stays, until a read is taken
  // (review P2O, B-160)
  page = fresh();
  gets.length = 0;
  const opened_by_one = page.open();
  await settle();
  gets.find((g) => g.url === API).answer({...before, room_name: 'Old room'}, 5, '1');
  gets.find((g) => g.url === HEIGHT_API).answer({height: 2, unit: 'm', entered: true});
  await opened_by_one;
  const late_open = page.open();                                       // opened again by the old run...
  await settle();
  const late_gets = gets.slice(-2);
  late_gets.find((g) => g.url === API).answer({...before, room_name: 'Old room'}, 5, '1');
  room.value = 'New room';
  const across_again = page.change(room, 'room_name', 'text');
  await settle();
  page.refresh();
  await settle();
  gets.at(-1).answer({...before, room_name: 'Old room'}, 5, '1');
  await settle();
  calls.at(-1).accept({...before, room_name: 'New room'}, 1, '2');
  await settle();
  gets.at(-1).fail();
  await across_again;
  await settle();
  late_gets.find((g) => g.url === HEIGHT_API).answer({height: 2, unit: 'm', entered: true});   // ...its height last
  await late_open;
  await settle();
  const after_late_open = document.getElementById('set-status').textContent;
  page.refresh();
  await settle();
  gets.at(-1).answer({...before, room_name: 'New room'}, 1, '2');
  await settle();
  out.across_runs_late_open = {said: after_late_open, then: document.getElementById('set-status').textContent,
                               room: page.shownValues().room_name};
  // the same with the read after it answering: just 'Saved.', and the room the Hub has
  page = fresh();
  gets.length = 0;
  const run_again = page.open();
  await settle();
  gets.find((g) => g.url === API).answer({...before, room_name: 'Old room'}, 5, '1');
  gets.find((g) => g.url === HEIGHT_API).answer({height: 2, unit: 'm', entered: true});
  await run_again;
  room.value = 'New room';
  const read_after = page.change(room, 'room_name', 'text');
  await settle();
  calls.at(-1).accept({...before, room_name: 'New room'}, 1, '2');
  await settle();
  gets.at(-1).answer({...before, room_name: 'New room'}, 1, '2');
  await read_after;
  out.across_runs_read = {said: document.getElementById('set-status').textContent, room: page.shownValues().room_name};

  // opened while the Hub does not answer: said so, nothing filled, and the page told it was not read (B-082)
  page = fresh();
  page.values = undefined;
  const unread = page.open();
  await settle();
  gets[0].fail();
  gets[1].answer({height: 2, unit: 'm', entered: true});
  const read_it = await unread;
  out.unread = {read_it, said: document.getElementById('set-status').textContent, values: page.values === undefined};
})().then(() => console.log(JSON.stringify(out)));
`, ctx);
