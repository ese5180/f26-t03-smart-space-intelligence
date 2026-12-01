import {Activity} from './activity.js';
import {BRANCH, DeviceString, icon} from './devices.js';
import {LightsPage} from './lights-page.js';
import {VoicePage, wakeButton} from './voice-page.js';
import {Volume} from './volume.js';
import {Closing} from './closing.js';
import {SafetyBanner, ask, postConfirmed, radarSummary, saveSettings} from './guard.js';
import {LiveGate, STATE_STALE_MS} from './live-state.js';
import {Power} from './power.js';
import {BoardsCard} from './boards-card.js';
import {radarView} from './geometry.js';
import {RoomPage, seenShare} from './room-page.js';
import {SettingsPage} from './settings-page.js';
import {SoftwarePage} from './software-page.js';
import {WifiPanel} from './wifi-panel.js';
import {playTour} from './tour.js';
import {RoomStage} from './stage/stage.js';
import {FlatStage} from './stage/flat.js';
import {ZoneEditor} from './zones.js';

const $ = (id) => document.getElementById(id);
const REPLAY_TAB = 'replay';
const TIMELINE_LIMIT = 300;
const RATE_SECONDS = 60;
const RATE_MAX = 12;
const RATE_HEIGHT = 44;
const RUN_EVERY_FRAMES = 3;
const SAY_HOLD_MS = 1200;
const MIN_RECORDING_BYTES = 50000;
const SVG_NS = 'http://www.w3.org/2000/svg';
const UPDATE_SHOWN_MS = 10 * 60 * 1000;
const UPDATE_WAIT_MS = 3 * 60 * 1000;
const HUB_PATIENCE_MS = 8000;
// The Hub sends its state every second: none for this long, with the connection still open, and what is shown is no
// longer what is going on (review of 11/23, B-014: stuck or failing, the figure still moved and new alerts never came)
const FRESH_ASK_MS = 3000;   // for /api/state after a stall: a request that hangs is given up (review 8, B-014)
const MAX_AREAS = 20;
const ROOM_API = '/api/rooms/default';
const PAGES = ['home', 'areas', 'room', 'lights', 'voice', 'devices', 'software', 'history', 'settings'];
const ROUTINE_WORDS = {
  bathroom: (d) => `In the bathroom for ${d.minutes} min`,
  night: (d) => `Up for ${d.minutes} min at night`,
  morning: () => 'Has not been up yet. Please say good morning',
  dnd: (d) => `Do not disturb on for ${d.hours} hours`,
  mismatch: (d) => (d.empty ? 'Marked rented, but has looked empty for over a day. Knock first' : 'Someone seems to be in, but it is marked not rented. Knock first'),
  service: () => 'Marked as being cleaned for over two hours',
  silent: (d) => `Not reporting for ${d.minutes} min. It can't tell you anything right now`,
  left: () => 'Went to the door in the night and has not been seen since',
};
const ROUTINE_ENDED = {bathroom: 'Out of the bathroom', night: 'Back in bed', morning: 'Up and about', dnd: 'Do not disturb is off',
  mismatch: 'Rented and occupied match again', service: 'Housekeeping finished', silent: 'Reporting again', left: 'Seen in the room again'};

function nightWords(night) {
  const trips = {0: 'not up', 1: 'up once', 2: 'up twice'}[night.up] ?? `up ${night.up} times`;
  const visits = {0: 'no bathroom visits', 1: 'one bathroom visit'}[night.bathroom] ?? `${night.bathroom} bathroom visits`;
  // gone from an empty room unseen is not still in bed (review 24A)
  const end = night.up_at ? ` to ${night.up_at}` : night.left_unseen ? ', left unseen' : ', still there';
  const bed = night.bed_at ? `in bed from ${night.bed_at}${end}${night.in_bed_min ? ` (${span(night.in_bed_min * 60)})` : ''}, ` : '';
  return `${bed}${trips}, ${visits}${night.longest_min ? `, longest ${night.longest_min} min` : ''}`;
}

// A length of time as people say it: seconds, minutes, or hours and minutes.
function span(seconds) {
  const minutes = Math.round(seconds / 60);
  if (seconds < 90) return `${seconds} s`;
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)} h${minutes % 60 ? ` ${minutes % 60} min` : ''}`;
}

const REST_PLACE = {bed: 'in bed', sofa: 'on the sofa', seat: 'in a chair'};
// What a bed or sofa concern (rest.py) is about, said of whoever it is.
const REST_WORDS = {
  sleep: (d) => `Someone has been ${REST_PLACE[d.place]} for ${span(d.still_s)}`,
  still: (d) => `Someone has not moved ${REST_PLACE[d.place]} for ${span(d.still_s)}`,
  sudden: (d) => `Someone went down suddenly ${REST_PLACE[d.place]} and has not moved for ${span(d.still_s)}`,
  night: (d) => `Someone got up in the night ${span(d.still_s)} ago and is not back in bed`,
};
const LEARNED_WHAT = {sleep: 'a night in bed is asked about after', still: 'keeping still in bed or on the sofa is asked about after', sofa: 'the sofa reminder comes after'};
const TOAST_MS = 3500;
const PARTLY_SEEN = .95;
const PASSING_WAVES = .8;
// How far the radar really sees with each profile. Fine stops at 6 m and TI's profiles reach about 80% of their last
// range bin (radar_cfg.h); on 11/2 someone 5.3 m away had a fifth of the points they had at 1.7 m. Standard reaches past
// any room, so the room's own range stands. Near works out range bins only to 4 m.
const REACH_M = {fine: 5.3, 'fine-tall': 5.3, 'near-tall': 4};
const SOURCE_NAMES = {live_radar: 'Live', replay: 'Recording', synthetic: 'Practice'};
const ZONE_WORDS = {occupied: 'Someone here', empty: 'Empty', unknown: 'Not sure'};
const ZONE_ICONS = {bed: 'bed', seat: 'bed', sofa: 'bed', bathroom: 'bathroom', door: 'door', path: 'path', curtain: 'curtain'};
const PLACES = {bed: 'by the bed', seat: 'in a chair', sofa: 'on the sofa', bathroom: 'by the bathroom', door: 'at the door', path: 'in the walkway', curtain: 'by the window'};
const HISTORY_EVENTS = new Set(['gateway.version', 'gateway.confirmed', 'gateway.updated', 'gateway.went_back', 'gateway.restart_done']);
const QUIET_EVENTS = new Set(['radar.link', 'light.link', 'speaker.link', 'alert.cleared', 'zone.state', 'zone.left', 'service.curtain']);
const TONE_ICONS = {good: 'check', warn: 'alert', bad: 'alert', wait: 'wait'};

const seconds = (ms) => `${(ms / 1000).toFixed(1)} s`;
const duration = (ms) => {
  const total = Math.max(0, Math.round(ms / 1000));
  return total < 60 ? `${total} s` : `${Math.floor(total / 60)} min ${total % 60} s`;
};
const clock = (ms) => {
  const total = Math.max(0, Math.floor(ms / 1000));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`;
};
const uptime = (ms) => {
  const total = Math.floor(ms / 1000);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor(total / 60) % 60;
  return `${hours ? `${hours} h ` : ''}${minutes} min ${total % 60} s`;
};
const time = (ms) => new Date(ms).toLocaleTimeString('en-GB');
const day = (ms) => new Date(ms).toLocaleDateString('en-GB', {day: 'numeric', month: 'short'});
const today = (ms) => new Date(ms).toDateString() === new Date().toDateString();
const moment = (ms) => `${day(ms)}, ${time(ms).slice(0, 5)}`;
const areaCount = (count) => `${count} ${count === 1 ? 'area' : 'areas'}`;

const ALERT_TEXT = {
  gateway_lost: (a) => a.never_heard ? `The gateway has not been heard from since FallSentry Hub started ${duration(a.silent_ms)} ago, so this room is not being watched. Check its power and Wi-Fi.` : `The gateway has been quiet for ${duration(a.silent_ms)}. Check its power and Wi-Fi.`,
  gateway_flapping: (a) => `The gateway lost its connection ${a.losses} times in a minute. Press RESET on the gateway, then check its Wi-Fi if it keeps happening.`,
  radar_stale: () => 'The radar has gone quiet. Areas say Not sure until it is back.',
  radar_down: () => 'The radar is not connected. Check that its radio board has power.',
  radar_unstable: () => 'The radar keeps reconnecting. Try moving it closer to the gateway.',
  frames_low: (a) => `The radar signal is weak: ${a.fps} of ${a.expected_fps} updates each second.`,
  frames_dropped: (a) => `${a.drops} radar updates were lost in the last minute.`,
};
const ALERT_NAMES = {
  gateway_lost: 'gateway quiet', gateway_flapping: 'gateway dropping', radar_stale: 'radar quiet', radar_down: 'radar not connected',
  radar_unstable: 'radar reconnecting', frames_low: 'weak radar signal', frames_dropped: 'lost radar updates',
};
const TIMELINE_TEXT = {
  'link.connected': () => 'Gateway connected',
  'link.lost': () => 'Lost contact with the gateway',
  'gateway.rebooted': () => 'Gateway restarted',
  'gateway.version': (d) => `Gateway software ${d.version}${d.confirmed ? '' : ', on trial'}`,
  'gateway.confirmed': (d) => `Gateway software ${d.version} is now permanent`,
  'gateway.version_unreported': () => 'Gateway did not report its software version',
  'gateway.identity_missing': (d) => `Gateway did not say which nodes it has within ${d.after_s} s: its readings are used, not known to be certified`,
  'gateway.updated': (d) => `Update finished in ${duration(d.frame_ms - d.lost_ms)}`,
  'gateway.went_back': (d) => `Went back to ${d.version_after}: ${d.version_before} never confirmed itself`,
  'gateway.restart_done': (d) => `Back after a restart in ${duration(d.frame_ms - d.lost_ms)}`,
  'radar.link': (d) => `Radar link ${d.link}`,
  'light.link': (d) => `Light strip link ${d.link}`,
  'speaker.link': (d) => `Speaker node link ${d.link}`,
  'radar.first_frame': () => 'Radar started reporting',
  'radar.stale': () => 'Radar went quiet',
  'radar.resumed': () => 'Radar is reporting again',
  'radar.rebooted': () => 'Radar restarted',
  'alert.raised': (d) => ALERT_TEXT[d.key]?.(d) ?? d.key,
  'alert.cleared': (d) => `Sorted: ${ALERT_NAMES[d.key] ?? d.key}`,
  'zone.entered': (d) => `Someone entered ${d.name}`,
  'zone.left': (d) => `Someone left ${d.name}`,
  'zone.state': (d) => `${d.name}: ${ZONE_WORDS[d.state]}`,
  'gesture.wave': (d) => `Wave seen${d.name ? ` in ${d.name}` : ''}`,
  'care.check': (d) => (REST_WORDS[d.rule] ? `${REST_WORDS[d.rule](d)}. Asking if they are OK` : 'Someone has not moved for a while. Asking if they are OK'),
  // The alarm, not "staff told": whether a message went to staff is its own line (Message sent by ntfy), and none goes
  // when no way of telling them is set up (UI review, 11/21)
  'care.alert': (d) => (d.voice === 'help' && d.track == null ? 'Someone asked for help out loud. Alarm raised'
    : REST_WORDS[d.rule] ? `${REST_WORDS[d.rule](d)}. Alarm raised` : 'Someone may need help. Alarm raised'),
  'care.remind': (d) => `On the sofa for ${span(d.still_s)}. Reminded to move about`,
  'care.cleared': (d) => ({moving: 'They are moving again', upright: 'They are up again', someone_there: 'Someone is there with them', acknowledged: d.by ? `${d.by} checked: they are OK` : 'Someone checked: they are OK', waved: 'They waved: they are OK', left: 'They left the room', off: 'Watching over the room was turned off', got_up: 'They got up', back_in_bed: 'Back in bed', morning: 'The night is over', said_fine: 'They said they are fine', on_sofa: 'They are on the sofa, which is not the floor', in_bed: 'They are in bed, which is not the floor', ok: 'Dealt with', area_gone: 'Its area was changed'}[d.reason] ?? 'No longer a concern'),
  'rest.learned': (d) => `Learned from ${d.samples}: ${LEARNED_WHAT[d.what]} ${span(d.value_s)} (was ${span(d.was_s)})`,
  'posture.changed': (d) => ({stand: 'Someone stood up', sit: 'Someone sat down', floor: 'Someone is on the floor', lie: 'Someone lay down'}[d.posture]),
  'care.waved': () => 'They may be waving for attention. The concern stays until someone has looked',
  'care.said_fine': (d) => (d.stage === 'alert' ? 'They said they are fine but are still down. Staff were told again' : 'They said they are fine but are still down. Still watching'),
  'care.called_again': () => 'Someone asked for help again',
  'alert.told_again': (d) => `Still nobody has said they looked. Alarm raised again (${d.times} times, ${d.open_min} min)`,
  'settings.safety': (d) => d.what === 'system' ? `FallSentry switched ${d.on ? 'on' : 'off'}` : `${{care: 'Fall alerts', rest: 'The bed and sofa rules', sensing: 'Sensing', alarm_light: 'The alarm light', siren: 'The alarm sound', voice: 'The voice assistant'}[d.what] ?? d.what} ${d.what === 'sensing' ? (d.on ? 'carried on' : 'paused') : `turned ${d.on ? 'on' : 'off'}`}`,
  flag: (d) => `Marked as wrong on the body view${d.what ? `: ${d.what}` : ''}`,
  'care.unknown': () => 'Can no longer see the room, so the concern is unresolved',
  'service.light': (d) => (d.on ? `Night path on at ${d.brightness}%${d.reason ? `: someone ${d.reason}` : ''}` : 'Night path off'),
  'service.curtain': (d) => ({open: 'Curtains opening', close: 'Curtains closing', stop: 'Curtains stopped', arrived: 'Curtains stopped moving'}[d.action]),
  'notify.sent': (d) => `Message sent by ${d.channel}`,
  'notify.failed': (d) => `Could not send a message by ${d.channel}`,
  'drill.walk': (d) => `Walked the room: ${d.seen} of ${areaCount(d.areas)} seen`,
  'drill.wave': (d) => `Tried waving: ${d.seen} of ${d.tries} seen${d.unasked ? `, ${d.unasked} without being asked` : ''}${d.held ? `, ${d.held} with a hand held up` : ''}`,
  'drill.posture': () => 'Stood, sat and lay down for the radar',
  'drill.full': (d) => (d.posture_right === null ? 'Went through every posture, but nothing was scored'
    : `Went through every posture: right ${Math.round(d.posture_right * 100)}% of the time${d.asked_after_s === null ? ', never asked' : `, asked after ${d.asked_after_s} s`}`),
  'drill.fall': (d) => (d.floor_after_s === null ? 'Went down to the floor, but it was not read there'
    : `Went down to the floor: read there after ${d.floor_after_s} s${d.asked_after_s === null ? '' : `, asked after ${d.asked_after_s} s`}${d.alerted_after_s === null ? '' : `, told staff after ${d.alerted_after_s} s`}`),
  'drill.seat': (d) => (d.posture_right === null ? 'Sat and raised a hand, but nothing was scored'
    : `Sat and raised a hand: posture right ${Math.round(d.posture_right * 100)}% of the time${d.waves ? `, ${d.waves} wave${d.waves === 1 ? '' : 's'} not made` : ''}`),
  'drill.places': (d) => (d.found.length ? `Marked ${d.found.length === 1 ? 'a place' : `${d.found.length} places`}` : 'No places were marked'),
  'drill.strip': (d) => (d.length ? `Found a light strip, ${d.length.toFixed(2)} m` : 'No light strip was found'),
  'drill.trace': (d) => (d.width ? `Walked the walls: about ${d.width} by ${d.depth} m` : 'Walked the walls, but not a whole lap'),
  'software.done': (d) => d.words,
  'routine.raised': (d) => ROUTINE_WORDS[d.what]?.(d) ?? 'Worth a look',
  'routine.bathroom_visit': () => 'Bathroom visit',
  'routine.night_summary': (d) => `Last night: ${nightWords(d)}`,
  'routine.cleared': (d) => (d.reason === 'unknown' ? 'Can no longer see the room, so that concern is unresolved' : ROUTINE_ENDED[d.what] ?? 'All well again'),
  'routine.away': () => 'Looks empty. Saving energy (decided, not sent)',
  'routine.night_trip': () => 'Got up in the night',
  'routine.back': (d) => `Someone is back after ${duration(d.away_s * 1000)}`,
  'routine.housekeeping': () => 'Looks empty and asked for cleaning. Knock first',
  'routine.service': (d) => (d.started ? 'Housekeeping started' : 'Housekeeping finished'),
  'wifi.chosen': (d) => `Gateway told to join ${d.ssid}`,
  'board.new': (d) => `${d.name} seen for the first time`,
  'gateway.skipped': (d) => `Found ${d.name}, but this room's gateway is ${d.own ?? 'another'}, so it was passed by`,
  'gateway.unnamed': (d) => (d.old === false ? 'Passed by a gateway that did not say which board it is within 10 seconds'
    : 'Passed by a gateway whose software, from before 0.3.16, does not say which board it is. Update it over USB to use it here'),
  'board.waiting': (d) => `${d.name} is not certified${d.gateway ? `, so ${d.gateway} does not use it` : ', so it is not used'}`,
  'board.certified': (d) => `${d.name} certified for ${d.gateway}`,
  'board.uncertified': (d) => `${d.name} is no longer certified`,
  'board.looking': (d) => `${d.gateway} is looking for a new ${d.kind === 'radar' ? 'radar' : 'light'} node`,
  'board.refused': (d) => `${d.name} is certified for ${d.owner ?? 'another gateway'}, so ${d.gateway} let it go`,
  'board.renamed': (d) => `A board is now called ${d.name}`,
  'board.forgotten': (d) => `${d.name} forgotten`,
  'wifi.forgotten': (d) => `Gateway forgot ${d.ssid}`,
  'room.shape': (d) => (d.custom ? 'Room shape saved' : 'Back to the sample room'),
  'care.adopted': () => 'The radar lost someone and found them again: still watching them',
  'room.radar_height': (d) => `Radar height set to ${d.height} m (was ${d.was} m)`,
  'voice.heard': (d) => `${d.text ? `Heard “${d.text}”: ` : 'Heard '}${HEARD_WORDS[d.meaning] ?? d.meaning}`,
  'room.saved': (d) => `Room layout saved with ${areaCount(d.zones)}`,
  'room.restored': (d) => `Went back to an earlier layout with ${areaCount(d.zones)}`,
};
// What the assistant heard, by what it meant (the words are kept only if Voice says so)
const HEARD_WORDS = {wake: 'its name', fine: '"I am fine"', help: 'a call for help', light: 'a light command', stop: '"stop"',
  unclear: 'something it did not understand', none: 'talk not meant for it', room: 'a room service request',
  chat: 'a question or a chat', dismiss: 'being sent away', others: 'talk to someone else, not answered',
  other_voice: 'another voice, not answered', volume: 'a change of its volume', abilities: 'a question about what it can do',
  time: 'a question about the time', date: 'a question about the date', yes: '"yes"', no: '"no"'};
const describe = (entry) => TIMELINE_TEXT[entry.kind]?.(entry.detail) ?? entry.kind;
// As the Hub's store.GROUPS: standing, sitting and on the floor are room activity, not devices
const eventGroup = (kind) => {
  if (kind.startsWith('alert.') || kind.startsWith('care.')) return 'alert';
  return ['zone.', 'room.', 'gesture.', 'service.', 'posture.'].some((start) => kind.startsWith(start)) ? 'zone' : 'device';
};

// The 3D room needs WebGL, which a crashed graphics process, a remote desktop or an old driver may not give: made
// first thing with nothing around it, its failing kept the page from connecting, showing alerts or sounding them
// (review of 11/23, B-015). Without it the room is not drawn and everything else goes on; any one call into the room
// that fails later is said once in the console, and the rest of that update still runs.
function makeStage() {
  let made;
  try {
    made = new RoomStage($('stage'), $('zone-overlay'));
  } catch (error) {
    console.error('S2I: the 3D room could not start', error);
    made = new FlatStage($('stage'), $('zone-overlay'), String(error?.message ?? error));
  }
  const failed = new Set();
  return new Proxy(made, {
    get(target, key) {
      const value = target[key];
      if (typeof value !== 'function' || key === 'constructor') return value;
      return (...args) => {
        try {
          return value.apply(target, args);
        } catch (error) {
          if (!failed.has(key)) {
            failed.add(key);
            console.error(`S2I: drawing the room (${String(key)}) failed`, error);
          }
          return undefined;
        }
      };
    },
  });
}

const stage = makeStage();
const editor = new ZoneEditor(stage, $('zone-overlay'), renderZoneForm);
const beads = new DeviceString($('beads'), selectDevice);
const branch = new DeviceString($('beads-branch'), selectDevice, BRANCH);
const roomPage = new RoomPage(stage, $('zone-overlay'), () => current()?.zones ?? [], () => startDrill('strip'));
roomPage.numberRead = () => ++shapeReads;   // the Room page's reads numbered with the app's
roomPage.confirmed = (shape, radar, asked, previous) => roomPageConfirmed(shape, radar, asked, previous);
roomPage.latest = () => confirmedRoom();
roomPage.reread = () => roomChanged();   // a save refused for a newer room: which is the Hub's now is read again
const activity = new Activity(() => ({outline: stage.outline, zones: current()?.zones ?? []}));
const settingsPage = new SettingsPage((values) => { $('room-name').textContent = values.room_name; });
const wifiPanel = new WifiPanel(() => current());
// The source chosen above, when it is a gateway or practice: tied to the first real gateway, it showed Gateway 1's
// connection with Gateway 2 chosen (sixth review, 11/21)
const softwarePage = new SoftwarePage(() => (current()?.kind === 'replay' ? null : current()) ?? hub?.gateways.find((g) => g.kind === 'gateway'));
const lightsPage = new LightsPage(() => liveSource());
const voicePage = new VoicePage();
const showWake = wakeButton($('wake-voice'), $('wake-voice-label'));
const volume = new Volume();
const safetyBanner = new SafetyBanner();
// Closing, or switching off, would end a check-in or an alarm in a real room: the dialog says so first
const someoneMayNeedHelp = () => Boolean(hub?.gateways.some((g) => g.kind === 'gateway' && g.care && g.care.stage !== 'remind'))
  || ['asking', 'alarm'].includes(hub?.voice?.state);
const closing = new Closing(someoneMayNeedHelp, () => {
  if (liveSocket?.readyState === WebSocket.OPEN || liveSocket?.readyState === WebSocket.CONNECTING) return;
  hubGone();
  connect();
});
const power = new Power(someoneMayNeedHelp);
const boardsCard = new BoardsCard((t) => moment(t));
let hub = null;
let selected = null;
let page = 'home';
let device = 'gateway';
let pickedZone = null;
let timeline = [];
let events = [];        // History's list: from the Hub's store, a page at a time, as far back as it goes
let eventsBehind = false;   // it shows earlier events, the newest left out to keep it to EVENTS_KEPT (Show latest)
let alertsAsked = 0;        // the same for History's Alerts, which a new choice of room starts afresh (review of P3Q)
let eventsAsked = 0;        // counts the asks for a page of History: only the last one's answer is used
let eventsOf = null;        // the room and the group the list holds: another, and it starts again
let eventsPaged = false;    // its first page is here: until then there is no earlier one to ask for
let eventsCaught = null;    // behind: {of, list} of the events that come meanwhile, of that room and group, for Show latest
let selects = 0;            // each choice of a room numbered: only the last one's History is asked for
// the build of this page, as the Hub said when it served it (review P2A: taken from the first state, one from
// a Hub updated since was taken for its own)
let webBuild = document.querySelector?.('meta[name="s2i-build"]')?.content || null;
let failedPage = null;      // the page shown, if its reads were not answered
let retryOpenAt = 0;        // and when it may be opened again
let openings = 0;           // each opening of a page numbered (remember)
const RETRY_OPEN_MS = 5000;
let shapeReads = 0;         // each read of the room numbered: only the last asked for is taken
let draftFrom = null;       // the version of the saved layout the Areas editor began from
let latestLayout = null;    // and the newest saved layout heard of
let layoutReads = 0;        // each read of the layout numbered: only the last asked for is taken
const CHANGED_ELSEWHERE = 'The areas were saved again somewhere else since you began. Saving yours replaces them.';
const SAVE_ASKS = 3;        // a save refused for a newer layout is asked about this many times at most
const BEGUN_UNREAD = -1;    // draftFrom for a draft begun before any saved areas were read
const BEGUN_BEFORE_READ = 'These changes were begun before the saved areas were read. Saving them replaces the saved areas.';
const STILL_READING = 'The saved areas are still being read. Try again in a moment.';
const NOT_ANSWERING = 'FallSentry Hub is not responding. Try again in a moment.';
let pageUpdated = false;    // and the Hub serves another now
const EVENTS_PAGE = 200;
let history = [];
let rate = new Array(RATE_SECONDS).fill(null);
let rateBars = [];
let framesThisSecond = 0;
let framesToRun = 0;
let view = 'model';
let closedUpdate = null;
let said = {key: '', at: 0};
let zoneNote = '';
let hubLostMs = null;
let liveSocket = null;
let lastStateMs = null;   // when the Hub's state last came, by this page's own steady clock (performance.now)
// No state to show as live: the Hub stalled on an open connection, or this connection has brought none yet. Frames and
// points are not shown meanwhile, and the banner says so (B-014; review of fac9b7a)
let stateStale = false;
const gate = new LiveGate();      // which pushed states are live (live-state.js)
let askingFresh = false;
let toastTimer = null;
let heardCue = '';

function current() {
  return hub?.gateways.find((g) => g.id === selected) ?? null;
}

function liveSource() {
  return hub?.gateways.find((g) => g.kind === 'gateway') ?? hub?.gateways.find((g) => g.kind === 'simulator') ?? null;
}

function chooseDefault() {
  if (selected || !hub) return;
  selectSource(liveSource()?.id ?? REPLAY_TAB);
}

function loadDevices() {
  loadImages();
  wifiPanel.load();
  loadFalls();
}

// Every rehearsed fall in one table, so a run of rehearsals can be read against SRS-09 (UI review, 11/21: each result
// was one line in History)
async function loadFalls() {
  const asked = selected;
  if (!asked) return;
  const response = await fetch(`/api/drills/falls?gateway=${encodeURIComponent(asked)}`);
  if (!response.ok || asked !== selected) return;
  const falls = await response.json();
  $('falls').hidden = !falls.length;
  if (!falls.length) return;
  const seconds = (s) => (s == null ? 'not reached' : `${Math.round(s)} s`);
  const alarms = falls.filter((f) => f.alerted_after_s != null).map((f) => f.alerted_after_s).sort((a, b) => a - b);
  $('falls-sum').textContent = `Rehearsed falls: ${falls.length}, the alarm raised in ${alarms.length}`
    + (alarms.length ? `, at a middle of ${Math.round(alarms[Math.floor((alarms.length - 1) / 2)])} s after the word to go down` : '');
  $('fall-rows').replaceChildren(...falls.map((f) => {
    const row = document.createElement('tr');
    const cleared = f.cleared_after_s ?? f.up_cleared_after_s;
    const cells = [[`${today(f.t_ms) ? '' : `${day(f.t_ms)}, `}${time(f.t_ms).slice(0, 5)}`, false],
      [f.kind === 'full' ? 'Everything in turn' : 'Go down to the floor', false],
      [f.kind === 'full' ? '' : seconds(f.floor_after_s), true], [seconds(f.asked_after_s), true], [seconds(f.alerted_after_s), true],
      [cleared == null ? '' : `${Math.round(cleared)} s`, true]];
    row.append(...cells.map(([text, number]) => Object.assign(document.createElement('td'), {textContent: text, className: number ? 'number' : ''})));
    return row;
  }));
}

async function selectSource(id) {
  selects += 1;
  const of = `${id}|${$('event-filter').value}`;
  selected = id;
  stage.clear();
  timeline = [];
  if (of !== eventsOf) {
    events = [];
    eventsBehind = false;
    // this room's and group's from now, before anything is asked for: until its first page was asked for, the list
    // was nobody's, and its alarm that came meanwhile went when the page was asked for (review 30C). The room
    // shown chosen again keeps its list, and what was kept for Show latest with it: cleared, an alarm not yet in the
    // store was gone (review 31C).
    eventsOf = of;
    eventsPaged = false;
    eventsCaught = null;   // the last room's: kept, its alarm was the first row of this one's (review 27C)
    $('events-earlier').hidden = $('events-latest').hidden = true;   // nothing earlier or later of this one yet
    clearAlerts();   // nor its Alerts: the replay let go of kept its bed's alarms there until asked again (review of P3Q)
  }
  alertsAsked += 1;
  // what was asked of History before is for an earlier choice: back to the same room, an earlier page asked before
  // went into the new list (review 31C)
  eventsAsked += 1;
  rate = new Array(RATE_SECONDS).fill(null);
  render();
  renderEvents();
  loadRecordings();
  loadHistory();
  if (page === 'devices') loadDevices();
  // Recent, History and its Alerts each asked for at once, none waiting on another: Recent slow to answer, or not
  // answering, held the other two back, and the room chosen showed no alarms (review of P3S). An answer for a choice
  // made since is let go of by each (selects, eventsAsked, alertsAsked).
  const recent = loadTimeline();
  if (page === 'history') loadEvents();
  if (page === 'history' && !$('panel-alerts').hidden) loadAlerts();
  await recent;
}

async function backToLive() {
  await fetch('/api/replay', {method: 'DELETE'});
  await selectSource(liveSource()?.id ?? REPLAY_TAB);
}

function mergeRecent(entries) {
  // The same event can arrive in a read and over the socket. Keep what this page has already heard, in the store's
  // order; an older answer must not take a newly pushed event out of Recent (B-165).
  const byId = new Map(entries.map((entry) => [entry.id, entry]));
  for (const entry of timeline) byId.set(entry.id, entry);
  timeline = [...byId.values()].sort((a, b) => a.id - b.id).slice(-TIMELINE_LIMIT);
}

async function loadTimeline() {
  // only the answer for the choice still shown: the replay let go of and chosen again is the same room, and the
  // answer asked before came after the new one and put its bed events back in Recent (review of P3P). Not answered,
  // or not read, Recent stays as it is and nothing else waits on it: thrown, the choice of a room asked for neither
  // History nor its Alerts (review of P3R)
  const asked = selected;
  const choice = selects;
  let entries;
  try {
    const response = await fetch(`/api/timeline?gateway=${encodeURIComponent(asked)}&limit=${TIMELINE_LIMIT}`);
    if (!response.ok || asked !== selected || choice !== selects) return;
    entries = await response.json();
  } catch {
    return;
  }
  if (asked !== selected || choice !== selects || !Array.isArray(entries)) return;
  mergeRecent(entries);
  renderEvents();
  renderRecent();
}

async function loadHistory() {
  // only the answer for the choice still shown: A's coming after B was chosen showed A's on B's (review of P3T)
  const asked = selected;
  const choice = selects;
  if (!asked || asked === REPLAY_TAB) {
    history = [];
    renderDetail(current());
    return;
  }
  let response;
  try {
    response = await fetch(`/api/devices/${encodeURIComponent(asked)}/history`);
  } catch {
    return;   // what was shown stays (review C5-13, B-082)
  }
  if (!response.ok || asked !== selected || choice !== selects) return;
  let rows;
  try {
    rows = await response.json();
  } catch {
    return;
  }
  if (asked !== selected || choice !== selects) return;
  history = rows;
  renderDetail(current());
}

function recordingName(name) {
  const stamp = name.match(/(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})Z/);
  if (!stamp) return name;
  const [, year, month, day, hour, minute, second] = stamp.map(Number);
  return new Date(Date.UTC(year, month - 1, day, hour, minute, second))
    .toLocaleString('en-GB', {weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});
}

async function loadRecordings() {
  let list;
  try {
    const response = await fetch('/api/recordings');
    if (!response.ok) throw new Error('not read');
    list = await response.json();
  } catch {
    return;   // the list shown stays (review C5-13, B-082)
  }
  const worthPlaying = list.filter((item) => item.bytes >= MIN_RECORDING_BYTES);
  $('recordings-empty').hidden = worthPlaying.length > 0;
  $('recording-rows').replaceChildren(...worthPlaying.map((item) => {
    const row = document.createElement('tr');
    const name = document.createElement('td');
    name.textContent = recordingName(item.name);
    name.title = item.name;
    const size = document.createElement('td');
    size.className = 'number';
    size.textContent = `${(item.bytes / 1e6).toFixed(1)} MB`;
    const action = document.createElement('td');
    action.className = 'number';
    const button = Object.assign(document.createElement('button'), {type: 'button', className: 'button', textContent: 'Play'});
    button.prepend(icon('play'));
    button.addEventListener('click', () => play(item.name));
    action.append(button);
    row.append(name, size, action);
    return row;
  }));
}

async function play(recording) {
  await fetch('/api/replay', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({recording, speed: Number($('speed').value)})});
  stage.clear();
  timeline = [];
  location.hash = 'home';
  await selectSource(REPLAY_TAB);
}

// What a real room's gateway is called, the same on its tab and in the alarm bar: the bar said "Gateway 1" of the tab
// called by its board's name (review of 11/23, B-079). Two gateways were both called "Gateway", one of them never
// found (11/20): numbered. One that says which board it is goes by that board's name (11/21: every board one to one).
function gatewayName(g) {
  const gateways = (hub?.gateways ?? []).filter((x) => x.kind === 'gateway');
  return g.board?.name ?? `Gateway${gateways.length > 1 ? ` ${gateways.indexOf(g) + 1}` : ''}`;
}

function renderSources() {
  const tabs = [];
  for (const g of hub?.gateways ?? []) {
    if (g.kind === 'gateway') tabs.push([g.id, gatewayName(g), !g.connected]);   // the missing one greyed
    if (g.kind === 'simulator') tabs.push([g.id, 'Practice', false]);
  }
  const nav = $('sources');
  nav.hidden = tabs.length < 2;
  const signature = tabs.map((t) => t.join('=')).join('|');
  if (nav.dataset.tabs !== signature) {
    nav.dataset.tabs = signature;
    nav.replaceChildren(...tabs.map(([id, label, away]) => {
      const button = Object.assign(document.createElement('button'), {type: 'button', textContent: label});
      if (away) Object.assign(button, {title: `${label} is not connected`}).dataset.away = 'true';
      button.dataset.id = id;
      button.addEventListener('click', () => selectSource(id));
      return button;
    }));
  }
  for (const button of nav.children) button.setAttribute('aria-pressed', String(button.dataset.id === selected));
  $('replay-banner').hidden = selected !== REPLAY_TAB;
  renderReplayControls();
}

// Pause, and a bar to go anywhere in the recording (UI review, 11/21). Going somewhere starts the recording again from
// there, with the ten minutes before it run through at once, as Watch does.
let seeking = false;

function renderReplayControls() {
  const replay = hub?.replay ?? {};
  const known = replay.first_ms != null && replay.last_ms != null && replay.last_ms > replay.first_ms;
  const seek = $('replay-seek');
  seek.disabled = !known || !replay.running;
  $('replay-pause').disabled = !replay.running;
  $('replay-pause').textContent = replay.paused ? 'Play' : 'Pause';
  $('replay-pause').setAttribute('aria-pressed', String(Boolean(replay.paused)));
  $('replay-hidden').hidden = !replay.hidden;
  if (!known) {
    $('replay-time').textContent = '';
    return;
  }
  seek.min = replay.first_ms;
  seek.max = replay.last_ms;
  if (!seeking && replay.at_ms != null) seek.value = replay.at_ms;
  const at = seeking ? Number(seek.value) : replay.at_ms ?? replay.first_ms;
  $('replay-time').textContent = `${time(at)} of ${time(replay.first_ms).slice(0, 5)}–${time(replay.last_ms).slice(0, 5)}`;
}

// Agreement withdrawn with a recording played: the Hub has let go of what it showed under what was agreed before, and
// this page lets go too, of the figures, Recent and History's list, and asks again (review of P3O: Recent still said
// someone entered the bed). Choosing the replay again starts every list of it afresh and drops answers still to come.
function replayReset() {
  if (selected !== REPLAY_TAB) return;
  eventsOf = null;
  selectSource(REPLAY_TAB);
}

// The Hub says which replay it is in every state: its own start, and how many times it let go of it. A slow page loses
// old messages, and the one telling it went with them (review of P3P); a Hub started again counts from 0 again, and by
// the count alone this page kept the earlier one's (review of P3Q). One not heard before lets go, once, however it
// came; the first heard is where this page starts.
// A Hub before versions says none: going back to one is a change too, once, not at its every state (review of P3R).
const NO_VERSION = 'none';
let replayVersion = null;
function replayVersionHeard(version, told = false) {
  const heard = version ?? NO_VERSION;
  const changed = heard !== replayVersion && (told || replayVersion !== null);
  replayVersion = heard;
  if (changed || (told && version == null)) replayReset();   // told by a Hub before versions: it let go
}

async function seekReplay() {
  seeking = false;
  const replay = hub?.replay;
  if (!replay?.recording) return;
  await fetch('/api/replay', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({recording: replay.recording, at_ms: Number($('replay-seek').value) + 30_000, speed: replay.speed ?? 1})});
  stage.clear();
  timeline = [];
  toast('Going there. The ten minutes before it run through first.');
}

function renderSourceLabel() {
  const label = $('source-label');
  const source = stage.fresh() ? stage.frame?.source : null;  // Names what is on screen now.
  label.dataset.source = source ?? 'none';
  label.textContent = SOURCE_NAMES[source] ?? 'Not connected';
  $('clock').textContent = time(Date.now()).slice(0, 5);
}

function radarState(g) {
  if (!g?.connected) return {tone: 'down', word: 'Not sure'};
  switch (g.radar.state) {
    case 'online': return {tone: 'good', word: 'Working'};
    case 'stale': return {tone: 'warn', word: 'Gone quiet'};
    case 'connecting': return {tone: 'warn', word: 'Connecting'};
    case 'offline': return {tone: 'down', word: 'Not connected'};
    default: return {tone: 'warn', word: 'Not sure'};
  }
}

function allGood(g) {
  return Boolean(g?.connected && g.radar.state === 'online' && !g.alerts.length);
}

// One sentence about the room and one about the system, in words a guest would use.
function sentence(g) {
  const healthy = allGood(g);
  if (hubLostMs !== null) return {line: 'Can\'t see the room right now', note: 'FallSentry Hub is not responding.', tone: 'bad'};
  // A drill's result, once it is over, does not stand over a concern: the headline went on saying "Every area was
  // seen" while the card said someone may need help (review of 11/23, B-078)
  const concern = g?.care && ['check', 'alert'].includes(g.care.stage);
  if (myDrill() && (myDrill().running || !concern)) return drillWords(myDrill());
  if (g?.kind === 'gateway' && g.nodes?.radar && !g.nodes.radar.certified) {
    return {line: 'The radar node is not certified', note: `${g.nodes.radar.name} is connected, and nothing it sends is used. If it is yours, certify it in Devices, Boards.`, tone: 'warn'};
  }
  if (hub?.safety?.system === false) return {line: 'FallSentry is switched off', note: 'The radar, the light strip and the voice assistant have stopped. Switch it on at the bottom of the left-hand bar.', tone: 'wait'};
  if (hub?.paused) return {line: 'Sensing is paused', note: 'Turn it back on in Settings.', tone: 'wait'};
  if (g?.care?.stage === 'remind') return {line: 'Time to move about', note: 'See the card below.', tone: 'wait'};
  if (g?.care) return {line: g.care.stage === 'alert' ? 'Someone may need help' : 'Is everyone OK?', note: 'See the card below.', tone: g.care.stage === 'alert' ? 'bad' : 'warn'};
  if (!g) {
    if (selected === REPLAY_TAB && hub?.replay.running) return {line: 'Starting the recording', tone: 'wait'};
    if (selected === REPLAY_TAB) return {line: 'Nothing is playing', note: 'Choose a recording in History.', tone: 'wait'};
    return {line: 'Looking for your gateway', note: 'Check it is plugged in and on the same Wi-Fi as this computer.', tone: 'wait'};
  }
  if (!stage.fresh()) {
    if (g.kind === 'replay') return hub.replay.running ? {line: 'A quiet moment in the recording', tone: 'wait'} : {line: 'The recording has finished', tone: 'wait'};
    if (!g.connected && g.gateway.last_packet_ms > 0) return {line: 'Can\'t see the room right now', note: 'The gateway has gone quiet. It usually comes back by itself.', tone: 'bad'};
    if (!g.connected) return {line: 'Looking for your gateway', note: 'Check it is plugged in and on the same Wi-Fi as this computer.', tone: 'wait'};
    if (g.radar.state === 'offline') return {line: 'Waiting for the radar', note: 'The gateway is on. Check that the radar\'s radio board has power.', tone: 'bad'};
    if (g.radar.state === 'connecting') return {line: 'Connecting to the radar', note: 'This takes about 10 seconds.', tone: 'wait'};
    if (g.radar.frame_age_ms !== null) return {line: 'Can\'t see the room right now', note: 'The radar stopped reporting. Areas say Not sure until it is back.', tone: 'bad'};
    return {line: 'Waiting for the radar', note: 'This takes about 10 seconds.', tone: 'wait'};
  }
  const count = stage.frame.targets.length;
  const occupied = g.zones.filter((z) => z.state === 'occupied');
  const alert = g.alerts[0];
  const health = alert
    ? {note: ALERT_TEXT[alert.key]?.(alert) ?? alert.key, tone: alert.level === 'bad' ? 'bad' : 'warn'}
    : {note: g.kind === 'replay' ? 'Played from a recording' : healthy ? 'Everything is working' : 'Connecting', tone: 'good'};
  if (count === 0) {
    if (g.zones.some((z) => z.state === 'unknown')) return {line: 'Checking the room', note: 'This takes about 10 seconds.', tone: 'wait'};
    const quiet = g.occupancy?.state === 'vacant' ? 'The room looks empty' : 'Nobody in view right now';
    if (stage.frame.beyond) return {line: quiet, note: 'The radar sees something past your walls. If someone is there, the room shape needs a look.', tone: 'wait'};
    if (alert || g.kind === 'replay') return {line: quiet, ...health};
    if (g.occupancy?.resting) return {line: quiet, ...health, note: 'Someone has not been seen leaving. They may be keeping still.'};
    if (g.occupancy?.state === 'occupied') return {line: quiet, ...health, note: 'Someone was here in the last few minutes. They may be keeping still or out of sight.'};
    return {line: quiet, ...health, note: 'Everything is working. Walk in and a figure will follow you.'};
  }
  if (count === 1) {
    const zone = standingIn(stage.frame.targets[0], occupied);
    return {line: zone ? `Someone is ${PLACES[zone.kind] ?? `in ${zone.name}`}` : 'Someone is in the room', ...health};
  }
  return {line: `${count} people sensed`, ...health};
}

function myDrill() {
  return hub?.drill?.gateway === selected ? hub.drill : null;
}

const times = (count) => (count === 1 ? 'once' : count === 2 ? 'twice' : `${count} times`);

function walkWords(drill) {
  const seen = drill.areas.filter((area) => area.seen);
  const next = drill.areas.find((area) => !area.seen);
  const past = drill.left_out.length ? ` ${drill.left_out.join(', ')} ${drill.left_out.length === 1 ? 'is' : 'are'} past the walls and left out.` : '';
  if (drill.running) return {line: `Walk to ${next.name}`, note: `${seen.length} of ${areaCount(drill.areas.length)} seen. Stay there a moment.${past}`, tone: 'wait'};
  const held = drill.breaks ? `The radar lost track of you ${times(drill.breaks)}.` : 'The radar kept hold of you all the way.';
  if (!next) return {line: 'Every area was seen', note: `${held}${past}`, tone: 'good'};
  const missed = drill.areas.filter((area) => !area.seen).map((area) => area.name).join(', ');
  return {line: `${seen.length} of ${areaCount(drill.areas.length)} seen`, note: `Not seen: ${missed}. Room shows what the radar can reach.${past}`, tone: 'warn'};
}

function waveWords(drill) {
  const progress = `Try ${drill.try} of ${drill.tries}. ${drill.seen} of ${drill.asked} waves seen so far.`;
  if (drill.running) {
    if (drill.phase === 'wave') return {line: 'Wave now', note: `${progress} Big, fast waves.`, tone: 'wait'};
    if (drill.phase === 'hold') return {line: 'Raise a hand and hold it still', note: `${progress} Do not wave. This must not be taken for a wave.`, tone: 'wait'};
    return {line: drill.phase === 'ready' ? 'Stand still' : 'Hand down, stand still', note: drill.phase === 'ready' ? 'Face the radar, about 2 metres away. It will chime at each step.' : progress, tone: 'wait'};
  }
  if (!drill.asked) return {line: 'Stopped', note: 'Nothing was tried.', tone: 'wait'};
  if (drill.away === drill.asked) return {line: 'Nobody was in view', note: 'Stand facing the radar, about 2 metres away, and try again.', tone: 'warn'};
  if (!drill.hands) return {line: 'No hand movement arrived', note: 'The radar\'s radio board may need newer software.', tone: 'bad'};
  const waves = drill.asked === 1 ? 'wave' : 'waves';
  const asked = drill.seen === drill.asked ? `All ${drill.asked} ${waves} seen` : `${drill.seen} of ${drill.asked} ${waves} seen`;
  const stray = drill.unasked ? `It also saw ${drill.unasked} when you had not been asked.` : 'It saw none when you had not been asked.';
  const held = drill.holds ? ` It took a raised hand for a wave ${drill.held ? times(drill.held) : 'not once'} in ${drill.holds} tries.` : '';
  const away = drill.away ? ` Nobody was in view for ${drill.away} of the tries.` : '';
  return {line: asked, note: `${stray}${held}${away}`, tone: drill.seen / drill.asked >= PASSING_WAVES && !drill.unasked && !drill.held ? 'good' : 'warn'};
}

const POSE_ASK = {stand: 'Stand up', sit: 'Sit down', lie: 'Lie down'};
const POSE_HOLD = {stand: 'Stay standing', sit: 'Stay sitting', lie: 'Stay lying down'};
const POSE_NAME = {stand: 'Standing', sit: 'Sitting', lie: 'Lying down'};

function postureWords(drill) {
  const step = `${drill.try} of ${drill.tries}.`;
  if (drill.running) {
    if (drill.phase === 'hold') return {line: POSE_HOLD[drill.pose], note: `${step} Keep still until the next chime.`, tone: 'wait'};
    return {line: POSE_ASK[drill.pose], note: `${step} Stay where the radar can see you.`, tone: 'wait'};
  }
  const measured = Object.entries(drill.heights).filter(([, height]) => height !== null);
  if (!measured.length) return {line: 'Nothing was measured', note: 'Stand in view of the radar and try again.', tone: 'bad'};
  if (measured.every(([, height]) => height === 0)) return {line: 'The radar gave no height', note: 'Its radio board needs the software that measures height.', tone: 'bad'};
  const heights = measured.map(([pose, height]) => `${POSE_NAME[pose]} ${height >= 0 ? '+' : ''}${height.toFixed(2)} m`).join(', ');
  return {line: 'Postures measured', note: `Top of the body, from the radar: ${heights}.`, tone: 'good'};
}

function traceWords(drill) {
  if (drill.running) return {line: 'Walk along your walls', note: `A step from the wall, all the way round. It finishes when you are back where you began. ${drill.walked} m so far.`, tone: 'wait'};
  if (!drill.room) return {line: 'That was not a whole lap', note: 'Walk all the way round and finish where you began.', tone: 'warn'};
  return {line: `About ${drill.room.width} by ${drill.room.depth} m`, note: 'A wall behind the radar or an alcove will need drawing in Room.', tone: 'good'};
}

const PLACE_ASK = {door: 'Stand in the doorway', bed: 'Lie on the bed', seat: 'Sit in your usual chair', bathroom: 'Stand at the bathroom door'};
const PLACE_NAME = {door: 'the door', bed: 'the bed', seat: 'the chair', bathroom: 'the bathroom door'};

function placesWords(drill) {
  if (drill.running) return {line: PLACE_ASK[drill.place], note: `${drill.step} of ${drill.steps}. Stay still for a few seconds. Skip anything this room does not have.`, tone: 'wait'};
  if (!drill.found.length) return {line: 'No places were marked', note: 'Nobody stayed still long enough in view of the radar.', tone: 'warn'};
  return {line: `Marked ${drill.found.map((kind) => PLACE_NAME[kind]).join(', ')}`, note: 'These are where the radar sees you, so they may not match the walls exactly.', tone: 'good'};
}

const SEAT_ASK = {
  sit: 'Sit still', sit_hold: 'Raise a hand and hold it, still sitting', sit_down: 'Hand down, keep sitting',
  sit_wave: 'Wave, still sitting', sit_reach: 'Lean forward and reach for something, still sitting', sit_back: 'Sit back',
  stand: 'Stand up and stay where you are', stand_hold: 'Raise a hand and hold it', stand_down: 'Hand down, keep standing',
  sit_again: 'Sit down', stand_again: 'Stand up again',
};

function seatWords(drill) {
  const pct = (share) => (share === null || share === undefined ? '-' : `${Math.round(share * 100)}%`);
  if (drill.running) {
    if (drill.phase === 'ready') return {line: 'Sit on a chair', note: 'One to two metres from the radar, facing it. It will chime at each step.', tone: 'wait'};
    return {line: SEAT_ASK[drill.phase] ?? drill.phase, note: `Step ${drill.try} of ${drill.tries}. Do it at the chime, then keep still.`, tone: 'wait'};
  }
  if (drill.posture_right === null) return {line: 'Stopped', note: 'Nothing was tried.', tone: 'wait'};
  const wrong = drill.wrong.length ? ` Read wrong most of the time in: ${[...new Set(drill.wrong.map((step) => SEAT_ASK[step]))].join('; ')}.` : '';
  const waves = drill.waves ? ` It heard ${drill.waves} wave${drill.waves === 1 ? '' : 's'} you did not make.` : ' It heard no wave you did not make.';
  const moved = drill.moved_m !== null ? ` Sitting, the figure moved up to ${drill.moved_m} m.` : '';
  const good = drill.posture_right >= .9 && (drill.hand_right ?? 1) >= .8 && !drill.waves;
  return {line: `Posture right ${pct(drill.posture_right)}, raised hand right ${pct(drill.hand_right)}`, note: `${moved}${waves}${wrong}`, tone: good ? 'good' : 'warn'};
}

const FALL_ASK = {stand: 'Stand still on the mat', down: 'Go down to the floor now', lie: 'Lie still', up: 'Get up and stand still'};

function fallWords(drill) {
  if (drill.running) {
    if (drill.phase === 'ready') return {line: 'Stand on a mat', note: 'Two to three metres from the radar, facing it, outside any chair or bed area. It chimes at each step.', tone: 'wait'};
    const left = drill.left_s !== null ? ` ${drill.left_s} s left.` : '';
    if (drill.phase === 'down') return {line: FALL_ASK.down, note: `Kneel, put your hands down, then lie on your side. Slowly: do not really fall.${left}`, tone: 'wait'};
    if (drill.phase === 'lie') {
      const read = drill.on_floor ? 'Read on the floor.' : 'Not read on the floor yet.';
      const told = drill.alerted ? ' It has told staff.' : drill.asked ? ' It has asked if you are all right.' : '';
      return {line: FALL_ASK.lie, note: `${read}${told}${left}`, tone: 'wait'};
    }
    return {line: FALL_ASK[drill.phase] ?? drill.phase, note: `Step ${drill.try} of ${drill.tries}.${left}`, tone: 'wait'};
  }
  if (drill.stood_right === null && drill.floor_after_s === null) return {line: 'Stopped', note: 'Nothing was tried.', tone: 'wait'};
  const floor = drill.floor_after_s === null ? 'Never read on the floor' : `On the floor after ${drill.floor_after_s} s`;
  const asked = drill.asked_after_s === null ? 'never asked' : `asked after ${drill.asked_after_s} s`;
  const alerted = drill.alerted_after_s === null ? 'never told staff' : `told staff after ${drill.alerted_after_s} s`;
  const lost = drill.lost_s ? ` The track was gone ${drill.lost_s} s while you lay there, ${drill.longest_lost_s} s at most.` : ' The track held all the time you lay there.';
  const extra = drill.extra_share ? ` A second person showed ${Math.round(drill.extra_share * 100)}% of the time.` : '';
  const up = drill.up_after_s === null ? ' It did not see you get up.' : ` Up again after ${drill.up_after_s} s.`;
  const good = drill.floor_after_s !== null && drill.asked_after_s !== null && drill.alerted_after_s !== null && !drill.extra_share;
  return {line: `${floor}, ${asked}, ${alerted}`, note: `${lost}${extra}${up}`, tone: good ? 'good' : 'warn'};
}

const FULL_ASK = {
  stand: 'Stand still', stand_hand: 'Raise a hand over your head and hold it', stand_lower: 'Hand down, keep standing',
  sit: 'Sit down on the chair and keep still', sit_hand: 'Raise a hand over your head and hold it, still sitting',
  sit_lower: 'Hand down, keep sitting', stand_up: 'Stand up and stay where you are', fall: 'Go down to the floor now',
  lie: 'Lie still', struggle: 'Struggle: move your arms and legs, try to get up but stay down', floor_wave: 'Wave for help, still on the floor',
  get_up: 'Get up and stand still',
};

function fullWords(drill) {
  const pct = (share) => (share === null || share === undefined ? '-' : `${Math.round(share * 100)}%`);
  if (drill.running) {
    if (drill.phase === 'ready') return {line: 'Stand by a chair, with a mat beside it', note: 'Two to three metres from the radar, facing it, outside any chair or bed area. It chimes at each step.', tone: 'wait'};
    const care = drill.alerted ? ' It has told staff.' : drill.asked ? ' It has asked if you are all right.' : '';
    const how = drill.phase === 'fall' ? ' Kneel, put your hands down, then lie on your side. Slowly: do not really fall.' : '';
    return {line: FULL_ASK[drill.phase] ?? drill.phase, note: `Step ${drill.try} of ${drill.tries}.${how}${care}`, tone: 'wait'};
  }
  if (drill.posture_right === null) return {line: 'Stopped', note: 'Nothing was tried.', tone: 'wait'};
  const wrong = drill.wrong.length ? ` Read wrong most of the time in: ${[...new Set(drill.wrong.map((step) => FULL_ASK[step]))].join('; ')}.` : '';
  const asked = drill.asked_after_s === null ? 'It never asked.' : `It asked ${drill.asked_after_s} s after going down`;
  const alerted = drill.alerted_after_s === null ? ', and never told staff.' : ` and told staff after ${drill.alerted_after_s} s.`;
  const kept = drill.cleared_down.length ? ` On the floor the concern ended in: ${drill.cleared_down.map((step) => FULL_ASK[step]).join('; ')}.` : ' Nothing on the floor ended the concern.';
  const waved = drill.passed_on ? ' The wave from the floor was passed on.' : '';
  const extra = drill.extra_share ? ` A second person showed ${pct(drill.extra_share)} of the time.` : '';
  const waves = drill.waves ? ` It heard ${drill.waves} wave${drill.waves === 1 ? '' : 's'} you did not make.` : '';
  const good = drill.posture_right >= .9 && (drill.hand_right ?? 1) >= .8 && drill.asked_after_s !== null && !drill.cleared_down.length && !drill.extra_share;
  return {line: `Posture right ${pct(drill.posture_right)}, on the floor ${pct(drill.floor_right)}, raised hand ${pct(drill.hand_right)}`,
          note: `${asked}${drill.asked_after_s === null ? '' : alerted}${kept}${waved}${extra}${waves}${wrong}`, tone: good ? 'good' : 'warn'};
}

// A wall by its length, as the room on the Room page shows it, since walls have no names.
function wallWord(index) {
  const outline = (savedShape ?? roomPage.custom)?.outline;
  if (!outline?.[index]) return 'a wall';
  const [a, b] = [outline[index], outline[(index + 1) % outline.length]];
  return `the ${Math.hypot(b[0] - a[0], b[1] - a[1]).toFixed(2)} m wall`;
}

function stripWords(drill) {
  const stops = drill.stops.length;
  const count = `${stops} stop${stops === 1 ? '' : 's'} so far.`;
  if (drill.running && drill.phase === 'ready') return {line: 'Go to one end of the light strip', note: `Stand beside it, close to the wall, facing the radar. Starting in ${drill.left_s} s.`, tone: 'wait'};
  if (drill.running) {
    if (drill.holding > 0) return {line: 'Stay still', note: `${count} Hold it for five seconds.`, tone: 'wait'};
    return {line: stops ? 'Take a step along the strip and stop' : 'Stand still beside the end of the strip',
            note: `${count} Stop for five seconds each time, at the other end too, then press Done.`, tone: 'wait'};
  }
  const found = drill.found;
  if (!found) return {line: 'Not enough stops', note: 'Stop at least twice beside the strip, five seconds each, one at each end.', tone: 'warn'};
  const left = found.left_out ? ` ${found.left_out} stop${found.left_out === 1 ? ' was' : 's were'} off the line and left out.` : '';
  if (found.wall === null) return {line: `You walked ${found.walked_m.toFixed(2)} m, but along no wall`, note: `No wall of the room runs within a metre of that line.${left} Check the room in Room.`, tone: 'warn'};
  const was = found.drawn ? ` Drawn before: ${found.drawn.length.toFixed(2)} m from ${found.drawn.at.toFixed(2)} m.` : '';
  return {line: `About ${found.length.toFixed(2)} m on ${wallWord(found.wall)}`,
          note: `It starts ${found.at.toFixed(2)} m from that wall's first corner. You stood ${found.away_m.toFixed(2)} m out from the wall.${was}${left}`, tone: 'good'};
}

function drillWords(drill) {
  if (drill.stopped === 'lost') return {line: 'The radar went quiet', note: 'Check it is working, then try again.', tone: 'bad'};
  if (drill.kind === 'trace') return traceWords(drill);
  if (drill.kind === 'places') return placesWords(drill);
  if (drill.kind === 'strip') return stripWords(drill);
  if (drill.stopped === 'time') return {...walkWords(drill), line: 'Out of time'};
  if (drill.kind === 'posture') return postureWords(drill);
  if (drill.kind === 'seat') return seatWords(drill);
  if (drill.kind === 'fall') return fallWords(drill);
  if (drill.kind === 'full') return fullWords(drill);
  return drill.kind === 'walk' ? walkWords(drill) : waveWords(drill);
}

async function startDrill(kind) {
  const problem = $('drill-problem');
  const response = await fetch('/api/drills', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({gateway: selected, kind})});
  problem.hidden = response.ok;
  if (!response.ok) {
    problem.textContent = (await response.json().catch(() => null))?.detail ?? 'That could not start.';
    toast(problem.textContent);
    return;
  }
  location.hash = 'home';
}

const endDrill = () => fetch('/api/drills', {method: 'DELETE'});

// A walked room, a found strip or marked places are saved on the Hub at once. A draft left unsaved on that page hid
// them, and saving the draft then wrote over them (sixth review, 11/21): asked first, the draft goes.
async function useResult(url, page) {
  // the walls traced turn the areas with them: both pages' drafts are asked about, and both read the result. Only the
  // Room page's was, and an Areas draft saved after it put the areas back as they were (review C5-11, B-080).
  const drafts = url.endsWith('/trace/use') ? [['Room', roomPage.editor], ['Areas', editor]]
    : [page === 'room' ? ['Room', roomPage.editor] : ['Areas', editor]];
  const dirty = drafts.filter(([, drafting]) => drafting.dirty).map(([name]) => name);
  if (dirty.length && !(await ask({title: 'Drop your unsaved changes?', ok: 'Use the result', keep: 'Keep my changes',
    body: `This is saved straight away, and your unsaved changes on the ${dirty.join(' and ')} page${dirty.length > 1 ? 's' : ''} would hide it.`}))) return;
  const response = await fetch(url, {method: 'POST'});
  if (!response.ok) {
    toast((await response.json().catch(() => null))?.detail ?? 'That could not be used.');
    return;
  }
  for (const [, drafting] of drafts) {   // nothing unsaved: each page reads the result
    drafting.saved = JSON.stringify(drafting === roomPage.editor ? drafting.shape : drafting.zones);
  }
  await endDrill();
  location.hash = page;
}

function drillActions(drill) {
  const again = {label: 'Try again', run: async () => { await endDrill(); startDrill(drill.kind); }};
  if (drill.running && drill.kind === 'strip') return [{label: 'Done', primary: true, run: endDrill}, {label: 'Stop', run: async () => { await endDrill(); endDrill(); }}];
  if (drill.kind === 'strip' && drill.found?.wall != null) return [{label: 'Use this strip', primary: true, run: () => useResult('/api/drills/strip/use', 'room')}, again, {label: 'Not now', run: endDrill}];
  if (drill.running && drill.kind === 'places') return [{label: 'Skip this one', run: () => fetch('/api/drills/places/skip', {method: 'POST'})}, {label: 'Stop', run: endDrill}];
  if (drill.running) return [{label: 'Stop', run: endDrill}];
  if (drill.kind === 'places' && drill.found.length) return [{label: 'Use these areas', primary: true, run: () => useResult('/api/drills/places/use', 'areas')}, {label: 'Try again', run: async () => { await endDrill(); startDrill(drill.kind); }}, {label: 'Not now', run: endDrill}];
  if (drill.room) return [{label: 'Use this shape', primary: true, run: () => useResult('/api/drills/trace/use', 'room')}, {label: 'Try again', run: async () => { await endDrill(); startDrill(drill.kind); }}, {label: 'Not now', run: endDrill}];
  return [{label: 'Done', primary: true, run: endDrill}, {label: 'Try again', run: async () => { await endDrill(); startDrill(drill.kind); }}];
}

function renderDrill(drill) {
  stage.setLongTrail(drill?.kind === 'walk' || drill?.kind === 'trace');
  // A wave trial chimes at every step, a hand going up or down included, so that nobody has to watch the screen
  const act = drill?.running && (['wave', 'seat', 'fall', 'full', 'strip'].includes(drill.kind) ? drill.phase !== 'ready' : drill.kind === 'posture');
  $('headline').dataset.go = String(Boolean(drill?.running && (drill.phase === 'wave' || (drill.kind === 'wave' && drill.phase === 'hold'))));
  const cue = drill?.running ? `${drill.phase}${drill.try ?? drill.stops?.length ?? ''}` : '';
  if (cue !== heardCue && act) chime();
  heardCue = cue;
}

const act = (action) => () => fetch('/api/sim/act', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({action})});

// The area under the person, since one who has just left another still counts there for a moment.
function standingIn(target, occupied) {
  const [x, y] = [target.x_mm / 1000, target.y_mm / 1000];
  return occupied.find((z) => x >= z.x0 && x <= z.x1 && y >= z.y0 && y <= z.y1) ?? occupied[0];
}

function practiceActions(g) {
  if (g?.kind !== 'simulator') return [];
  return [{label: 'Play the tour', primary: true, run: () => playTour(act, toast)}, {label: 'Wave by the window', run: act('wave')}, {label: 'Fall down', run: act('fall')},
    {label: 'Get up', run: act('get_up')}, {label: 'Go to the bathroom', run: act('bathroom')}, {label: 'Go out', run: act('go_out')}, {label: 'Come back', run: act('get_up')}];
}

function fallbackActions() {
  const practice = hub?.gateways.find((g) => g.kind === 'simulator');
  return [...(practice ? [{label: 'Try practice mode', primary: true, run: () => selectSource(practice.id)}] : []), {label: 'Watch a recording', run: openRecordings}];
}

function sayActions(g) {
  if (myDrill()) return drillActions(myDrill());
  if (selected === REPLAY_TAB && !hub?.replay.running) return [{label: 'Choose a recording', run: openRecordings}];
  if (!g && selected !== REPLAY_TAB) return fallbackActions();
  if (g?.kind === 'gateway' && !g.connected) return fallbackActions();
  return practiceActions(g);
}

function renderSay(g) {
  const say = sentence(g);
  const key = `${say.line}|${say.note ?? ''}|${say.tone}`;
  const now = performance.now();
  if (key !== said.key && (now - said.at >= SAY_HOLD_MS || myDrill())) {
    said = {key, at: now};
    $('headline').textContent = say.line;
    const note = $('note');
    note.dataset.tone = say.tone;
    note.hidden = !say.note;
    note.replaceChildren(icon(TONE_ICONS[say.tone]), Object.assign(document.createElement('span'), {textContent: say.note ?? ''}));
  }
  const actions = sayActions(g);
  const box = $('say-actions');
  const signature = actions.map((a) => a.label).join('|');
  if (box.dataset.signature !== signature) {
    box.dataset.signature = signature;
    box.replaceChildren(...actions.map((action) => {
      const button = Object.assign(document.createElement('button'), {type: 'button', className: `button${action.primary ? ' primary' : ''}`, textContent: action.label});
      button.addEventListener('click', action.run);
      return button;
    }));
  }
}

function openRecordings() {
  showHistoryTab('recordings');
  location.hash = 'history';
}

function renderZones(g) {
  const zones = g?.zones ?? [];
  stage.setZones(zones);
  const list = $('zones');
  if (!zones.length) {
    list.dataset.keys = '';
    list.replaceChildren(Object.assign(document.createElement('li'), {className: 'empty', textContent: 'No areas yet. Add one in Areas.'}));
    return;
  }
  if (list.dataset.keys !== zones.map((z) => `${z.id}=${z.kind}`).join('|')) {
    list.dataset.keys = zones.map((z) => `${z.id}=${z.kind}`).join('|');
    list.replaceChildren(...zones.map((zone) => {
      const item = document.createElement('li');
      const button = document.createElement('button');
      button.type = 'button';
      const token = document.createElement('i');
      token.className = 'token';
      token.append(icon(ZONE_ICONS[zone.kind] ?? 'other'));
      button.append(token, document.createElement('b'), document.createElement('span'));
      button.addEventListener('click', () => openArea(zone.id));
      item.append(button);
      return item;
    }));
  }
  zones.forEach((zone, index) => {
    const item = list.children[index];
    const visit = myDrill()?.areas?.find((area) => area.id === zone.id);
    item.dataset.state = zone.state;
    item.dataset.visit = visit ? String(visit.seen) : '';
    const [, name, word] = item.firstChild.children;
    name.textContent = zone.name;
    word.textContent = visit ? (visit.seen ? 'Seen' : 'Not yet') : ZONE_WORDS[zone.state];
  });
}

function openArea(id) {
  pickedZone = id;
  if (page === 'areas') editor.select(id);
  location.hash = 'areas';
}

function curtainWords(g) {
  const {position, moving} = g.services.curtain;
  if (moving) return 'Moving';
  return position > .9 ? 'Open' : position < .1 ? 'Closed' : 'Part open';
}

// What a fall needs to reach someone, at a glance on Home: the real room's radar, the speaker, the light strip and a
// way of telling staff, none of them switched off (UI review, 11/21: Home showed hotel buttons, not whether an alarm
// would reach anyone)
function renderReady() {
  const real = (hub?.gateways ?? []).filter((x) => x.kind === 'gateway');
  const g = real.find((x) => x.connected) ?? real[0];
  const safety = hub?.safety ?? {};
  const voice = hub?.voice;
  const staff = hub?.staff;
  const items = [
    ['Fall alerts are on', safety.system !== false && safety.care !== false && safety.sensing !== false,
      safety.system === false ? 'FallSentry is switched off.' : safety.sensing === false ? 'Sensing is paused.' : 'Turned off in Settings.'],
    ['The radar sees the room', g?.connected && g.radar?.state === 'online' && g.nodes?.radar?.certified !== false,
      !g ? 'No real gateway is set up.' : !g.connected ? 'The gateway is not connected.'
        : g.nodes?.radar?.certified === false ? 'The radar node is not certified (Devices, Boards).' : 'The radar is not reporting.'],
    ['The speaker can ask and sound the alarm', voice?.running && voice.node?.connected && safety.siren !== false,
      !voice?.running ? 'The voice assistant is not running.' : !voice.node?.connected ? 'The speaker node is not connected.' : 'The alarm sound is off (Voice).'],
    ['The light strip can show it', g?.lights?.online && safety.alarm_light !== false && g.nodes?.light?.certified !== false,
      g?.nodes?.light?.certified === false ? 'The light node is not certified (Devices, Boards).'
        : !g?.lights?.online ? 'The light node is not connected.' : 'The alarm light is off (Lights).'],
    ['Staff get a message', staff?.ways?.length > 0 && !g?.staff_last?.failed?.length,
      !staff?.ways?.length ? 'Nothing is set up. Add a phone in Settings, Messages.' : `The last message did not go through (${g?.staff_last?.failed?.join(', ')}).`],
  ].map(([name, good, fix]) => ({name, good: Boolean(good), fix}));
  const list = $('ready');
  const signature = JSON.stringify(items.map((item) => [item.name, item.good]));
  if (list.dataset.signature === signature) return;
  list.dataset.signature = signature;
  list.replaceChildren(...items.map((item) => {
    const row = document.createElement('li');
    row.dataset.good = item.good;
    row.append(icon(item.good ? 'check' : 'alert'), Object.assign(document.createElement('span'), {textContent: item.name}));
    if (!item.good) row.append(Object.assign(document.createElement('small'), {textContent: item.fix}));
    return row;
  }));
}

// The morning handover on Home, 05:00 to 13:00: what the night held for the real room, so the day shift starts knowing
// (UI review, 11/21: the night summary was one History line, and the night's alerts were not summed up anywhere)
const MORNING = [5, 13];
let morningFor = '';

async function loadMorning() {
  const now = new Date();
  const real = (hub?.gateways ?? []).find((g) => g.kind === 'gateway');
  const shown = now.getHours() >= MORNING[0] && now.getHours() < MORNING[1] && real;
  $('morning').hidden = !shown;
  if (!shown) return;
  const key = `${real.id}|${now.toDateString()}|${Math.floor(now.getMinutes() / 10)}`;
  if (key === morningFor) return;
  morningFor = key;
  const [fromHour, fromMinute] = (hub?.safety?.night_from ?? '21:00').split(':').map(Number);
  const night = new Date(now);
  night.setDate(now.getDate() - 1);
  night.setHours(fromHour, fromMinute, 0, 0);
  const since = hub?.safety?.night_from ?? '21:00';
  const [concerns, summaries] = await Promise.all([
    fetch(`/api/incidents?gateway=${encodeURIComponent(real.id)}&days=1`).then((r) => (r.ok ? r.json() : [])),
    fetch(`/api/timeline?gateway=${encodeURIComponent(real.id)}&only=routine.night_summary&limit=1`).then((r) => (r.ok ? r.json() : [])),
  ]);
  // by when it asked or raised the alarm: a long night in bed began before the night did (third review, 11/21)
  const overnight = concerns.filter((c) => (c.asked_ms ?? c.alarm_ms ?? c.since_ms) >= night.getTime());
  const alarms = overnight.filter((c) => c.alarm_ms != null);
  const slowest = Math.max(0, ...alarms.filter((c) => c.end_ms != null).map((c) => Math.round((c.end_ms - c.alarm_ms) / 1000)));
  const open = overnight.filter((c) => c.end_ms == null).length;
  const summary = summaries.find((e) => e.t_ms >= night.getTime());
  const parts = [!overnight.length ? `No check-ins or alarms since ${since}.`
    : `${overnight.length} check-in${overnight.length === 1 ? '' : 's'} since ${since}, ${alarms.length} of them an alarm${alarms.length && slowest ? `, the slowest answered in ${span(slowest)}` : ''}.`];
  if (open) parts.push(`${open} still open.`);
  if (summary) parts.push(`${nightWords(summary.detail)}.`);
  $('morning-line').textContent = parts.join(' ');
}

// What the light strip shows, as its light node said: not what the rules ask of it, which it may have refused or shown
// as a steady colour (review 11, B-092).
function stripShows(lights, off, scene) {
  const steady = lights.effect === 'static';
  const words = {off, scene, path: 'Lighting the way', asking: steady ? 'Steady amber: asking' : 'Breathing amber: asking',
    alarm: steady ? 'Steady red: calling for help' : 'Blinking red: calling for help'};
  const asked = {asking: 'asking', alarm: 'the alarm'}[lights.wanted];
  if (asked && lights.showing !== lights.wanted) {   // the alarm or the question not yet on it
    return lights.result && lights.result !== 'ok' && !lights.waiting
      ? `The light strip did not take ${asked} (${lights.result}). Trying again` : `Telling the light strip to show ${asked}`;
  }
  if (lights.showing) return words[lights.showing];
  return lights.waiting ? 'Telling the light strip' : 'Not sure what the light strip shows';
}

function renderSoon(g) {
  const list = $('soon');
  const lit = g?.light.state === 'online';
  const practice = g?.services.carried_out;
  const light = g?.lights?.online ? stripShows(g.lights, 'Light strip off', 'Light strip on') : practice ? (g.services.light.on ? `On at ${g.services.light.brightness}% (practice)` : 'Off (practice)') : lit ? 'Light strip connected' : 'Lights the way from bed to bathroom';
  const curtain = practice ? `${curtainWords(g)} (practice)` : g?.hands ? 'Your wave is seen. The curtain is not connected yet' : 'Open with a wave of your hand';
  const signature = `${light}|${curtain}`;
  if (list.dataset.signature === signature) return;
  list.dataset.signature = signature;
  const row = (glyph, name, note) => {
    const item = document.createElement('li');
    const token = document.createElement('i');
    token.className = 'token';
    token.append(icon(glyph));
    item.append(token, Object.assign(document.createElement('b'), {textContent: name}), Object.assign(document.createElement('span'), {textContent: note}));
    return item;
  };
  list.replaceChildren(row('light', 'Night light', light), row('curtain', 'Curtains', curtain));
}

// Who was told, said as it is: with no way of telling staff set up only this screen, the speaker and the light know
// (UI review, 11/21: the card said "Staff have been told" with nothing set up). By what is known of the room's current
// alarm's message (alert_state), as the voice says it: with no answer yet, the page said staff had been told while the
// voice said it was trying, and it counted the room's alarms and reminders as that one's (review of P3AM). What
// became of this alarm's message and what is set up now are said apart: ways taken away after it went, the page said
// nothing had been set up; one added after it began, that one was set up now and so nobody had been left untold
// (review of P3AN).
function toldWords(g) {
  const staff = hub?.staff;
  const told = g?.told;
  const open = told ? ` Open ${span(Math.round((Date.now() - told.since_ms) / 1000))}.` : '';
  if (g?.kind === 'simulator' && staff && !staff.practice) return 'Practice: no message goes to staff.';
  const unset = Boolean(staff && !staff.ways.length);   // no way of telling staff set up now
  // unknown: only that it is trying, or with nothing set up, that nothing went (as the voice, VoiceService._honest)
  const known = ['sent', 'failed', 'none', 'trying'].includes(g?.alert_state) ? g.alert_state : unset ? 'none' : 'trying';
  const failed = g?.staff_last?.failed || [];
  const ways = failed.length ? ` (${failed.join(', ')})` : '';
  if (known === 'none') {
    return unset ? `No message to staff is set up (Settings), so only this screen, the speaker and the light strip know.${open}`
      : `No message went to staff when this began: no way of telling them was set up then. Set up now: ${staff ? staff.ways.join(', ') : 'not known'}.${open}`;
  }
  const now = unset ? ' Nothing is set up to tell staff now (Settings).' : '';
  if (known === 'trying') return `Telling staff now; it is not known yet that the message went through.${now}${open}`;
  if (known === 'failed') return `The message to staff did not go through${ways}.${now}${open}`;
  const count = told?.times > 1 ? ` Alarms and reminders in this room so far: ${told.times}.` : '';
  // the latest message's ways only: one that went before is not taken back (review of P3AN)
  const latest = g.staff_last?.all_failed ? ` The latest message did not go through${ways}.`
    : failed.length ? ` The latest message did not go by ${failed.join(', ')}.` : '';
  return `Staff have been told.${latest}${count}${now}${open}`;
}

// Who said they are OK, remembered on this computer so that one click still does it (SEC-03: every acknowledgement logged)
function checkedBy() {
  const name = $('care-by').value.trim();
  try {
    if (name) localStorage.setItem('s2i.checkedBy', name);
  } catch {
    // a private window keeps nothing; the name still goes with this one
  }
  return name;
}

// Both They are OK buttons wait for the Hub's answer, are not pressed twice meanwhile, and say if it did not take: the
// page said nothing either way, and staff took it as done while the Hub went on telling them (review of 11/23, B-035).
let acknowledging = false;
const ACK_WAIT_MS = 8000;   // for the Hub's answer to They are OK

async function acknowledge(gateway) {
  if (acknowledging || !gateway) return;
  acknowledging = true;
  const buttons = [$('care-ok'), $('care-bar-ok')];
  for (const button of buttons) button.disabled = true;
  // an answer that never comes is given up on too, and said as not known: the Hub may have taken it (review 11)
  const giveUp = new AbortController();
  const timer = setTimeout(() => giveUp.abort(), ACK_WAIT_MS);
  try {
    const reply = await fetch('/api/care/ack', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({gateway, by: checkedBy()}), signal: giveUp.signal});
    if (!reply.ok) {
      const detail = (await reply.json().catch(() => null))?.detail;
      toast(`Not recorded: ${typeof detail === 'string' ? detail : 'FallSentry Hub did not take it'}. Press They are OK again.`);
    }
  } catch {
    toast(giveUp.signal.aborted
      ? 'FallSentry Hub has not answered, so it is not known whether this was recorded. If the concern is still shown, press They are OK again.'
      : 'Not recorded: FallSentry Hub is not answering. Press They are OK again, or go and look.');
  } finally {
    clearTimeout(timer);
    acknowledging = false;
    for (const button of buttons) button.disabled = false;
  }
}

// What a recording or practice shows is said as theirs: on a narrow window the bar carries the selected one too, and a
// replay said "Staff have been told. Please go and look." of a moment long past (review 14, B-034)
const SOURCE_LABEL = {replay: 'Recording', simulator: 'Practice'};

// What a screen reader says of an alarm: one title at a time, once for each concern and each stage of it. The card and
// the bar were alerts themselves, and their words, which count the seconds, were read out again every second (review
// of 11/23, B-083); then both wrote theirs to the one place in turn, and an alarm begun with the same title as one just
// ended went unsaid (review 19B). Said: the loudest on screen, the card's first among equals.
let announcedKey = null;

function announceCare(g) {
  const shown = [];
  if (page === 'home' && g?.care && !$('care').hidden) shown.push({g, rank: g.care.stage === 'alert' ? 2 : 1, card: true});
  for (const c of liveConcerns()) {
    if (!shown.some((s) => s.g.id === c.g.id)) shown.push(c);
  }
  // a real room before practice or a recording of the same stage: on Practice, its card's alarm kept a real one from
  // being said at all (review 22C); then the card before the bar
  const real = (s) => (s.g.kind === 'gateway' ? 1 : 0);
  const best = shown.sort((a, b) => b.rank - a.rank || real(b) - real(a) || (b.card ? 1 : 0) - (a.card ? 1 : 0))[0];
  const region = $('care-announce');
  if (!best) {
    announcedKey = null;   // over: the next one is said, whatever its title
    region.textContent = '';
    return;
  }
  const {care} = best.g;
  const key = `${best.g.id}|${care.track}|${care.since_ms}|${care.stage}`;
  if (key === announcedKey) return;
  announcedKey = key;
  const rooms = (hub?.gateways ?? []).filter((x) => x.kind === 'gateway').length;
  const title = careWords(care, best.g).title;
  const text = !best.card && (shown.length > 1 || rooms > 1) ? `${title} (${best.name ?? gatewayName(best.g)})` : title;
  // emptied first, so the same words for another concern are read as new
  region.textContent = '';
  setTimeout(() => {
    if (announcedKey === key) region.textContent = text;
  }, 50);
}

function careWords(care, g) {
  // With S²I Hub not updating the page, what a live room shows is how it was: said so first, as a recording's is
  // (B-075). A recording or practice keeps saying what it is (review 18A).
  const label = SOURCE_LABEL[g?.kind] ?? (hubLostMs !== null ? 'Last heard' : null);
  const words = roomCareWords(care, g);
  return label ? {...words, title: `${label}: ${words.title.charAt(0).toLowerCase()}${words.title.slice(1)}`} : words;
}

// What to do about it: a recording tells nobody and asks nobody to go
function goAndLook(g) {
  return g?.kind === 'replay' ? 'This happened in the recording; nothing goes to staff from a replay.' : `${toldWords(g)} Please go and look.`;
}

function ifFine(g, what) {
  return g?.kind === 'replay' ? 'This happened in the recording.' : `If you are fine, ${what}.`;
}

function roomCareWords(care, g) {
  if (care.rule === 'sofa') return {title: 'Time to move about', note: `On the sofa for ${span(care.still_s)}. Get up and walk around for a few minutes.`};
  if (REST_WORDS[care.rule]) {
    const what = REST_WORDS[care.rule](care);
    return care.stage === 'alert' ? {title: 'Someone may need help', note: `${what}. ${goAndLook(g)}`}
      : {title: 'Is everyone OK?', note: `${what}. ${ifFine(g, care.rule === 'night' ? 'go back to bed or wave' : 'move about or wave')}`};
  }
  if (care.voice === 'help' && care.track == null) {
    return {title: 'Someone asked for help', note: `Someone asked for help out loud ${span(care.still_s)} ago. ${goAndLook(g)}`};
  }
  const minutes = care.still_s >= 90 ? `${Math.round(care.still_s / 60)} min` : `${care.still_s} s`;
  const where = care.floor ? 'Someone looks to be on the floor and has not moved' : care.lost ? 'The radar lost sight of someone who stopped moving' : care.abrupt ? 'Someone stopped suddenly and has not moved' : 'Someone has not moved';
  const fine = care.said_fine ? ' They said they were fine but have not got up.' : '';
  return care.stage === 'alert' ? {title: 'Someone may need help', note: `${where} for ${minutes}.${fine} ${goAndLook(g)}`}
    : {title: 'Is everyone OK?', note: `${where} for ${minutes}.${fine} ${ifFine(g, 'wave or move around')}`};
}

// One chime for each new concern and each new stage; while staff are being called it comes again every half minute
// until someone answers (UI review, 11/21: one 0.6 s chime was easy to miss)
const CHIME_AGAIN_MS = 30_000;
const chimed = new Map();

function chimeFor(id, stage) {
  // Not while S²I Hub has stopped updating the page: rung on, an alarm ended since sounded as if it still was, and
  // nothing told the two apart (review of 11/23, B-075). The banner and the card say what to do.
  if (hubLostMs !== null) return;
  const last = chimed.get(id);
  const now = Date.now();
  if (last?.stage === stage && !(stage === 'alert' && now - last.at >= CHIME_AGAIN_MS)) return;
  chimed.set(id, {stage, at: now});
  chime();
}

function liveConcerns() {
  const gateways = (hub?.gateways ?? []).filter((g) => g.kind === 'gateway');
  const rank = {check: 1, alert: 2};
  return gateways.filter((g) => g.care && rank[g.care.stage])
    .map((g) => ({g, name: gatewayName(g), rank: rank[g.care.stage]}))
    .sort((a, b) => b.rank - a.rank);
}

// A real room's concern on every page, whichever source is being looked at (UI review, 11/21: the card showed only on
// Home and only for the selected source, so practice or a replay hid a real alarm)
function renderCareBar() {
  // narrow (half a screen), the card may be below the fold: the bar, which stays at the top, says it too (B-034)
  const shownOnCard = page === 'home' && !NARROW.matches ? selected : null;
  const concerns = liveConcerns();
  for (const id of [...chimed.keys()]) {
    if (!concerns.some((c) => c.g.id === id) && id !== selected) chimed.delete(id);
  }
  for (const {g} of concerns) chimeFor(g.id, g.care.stage);
  const others = concerns.filter((c) => c.g.id !== shownOnCard);
  if (NARROW.matches && page === 'home') {
    // the room on the card, practice too, whose card may be below the fold (B-034); not chimed here, as before
    const g = hub?.gateways?.find((x) => x.id === selected && x.kind !== 'gateway' && ['check', 'alert'].includes(x.care?.stage));
    if (g) others.push({g, name: SOURCE_LABEL[g.kind] ?? 'Practice', rank: g.care.stage === 'alert' ? 2 : 1});
  }
  const bar = $('care-bar');
  bar.hidden = !others.length;
  const worst = concerns[0];
  const last = hubLostMs !== null ? 'Last heard: ' : '';   // the tab too says it is out of date (review 18A)
  document.title = !worst ? 'FallSentry Hub' : worst.g.care.stage === 'alert' ? `${last}Someone may need help · FallSentry Hub` : `${last}Is everyone OK? · FallSentry Hub`;
  if (!others.length) return;
  const {g, name} = others[0];
  const words = careWords(g.care, g);
  bar.dataset.stage = g.care.stage;
  bar.dataset.gateway = g.id;
  // the room named whenever there is more than one: with one alarm of two rooms, it did not say which (B-079)
  const rooms = (hub?.gateways ?? []).filter((x) => x.kind === 'gateway').length;
  const title = `${words.title}${concerns.length > 1 || rooms > 1 ? ` (${name})` : ''}`;
  $('care-bar-title').textContent = /[?!.]$/.test(title) ? title : `${title}.`;
  const more = (g.open ?? 1) > 1 ? ` ${g.open} concerns are open here.` : '';
  $('care-bar-note').textContent = (others.length > 1 ? `${words.note}${more} Another room needs a look too.` : `${words.note}${more}`)
    + staleWords(g);
  $('care-bar-ok').textContent = (g.open ?? 1) > 1 ? 'They are all OK' : 'They are OK';
}

// One AudioContext for the page: a new one for every chime was never closed, and the browser allows only so many
// (review of 11/23, B-033). A browser that keeps sound off until the page is clicked says nothing of it, so the page does.
let chimeAudio = null;

function chime() {
  try {
    chimeAudio ??= new AudioContext();
    const audio = chimeAudio;
    if (audio.state === 'suspended') {
      audio.resume().catch(() => {});
      soundBlocked(audio.state === 'suspended');
    }
    const tone = audio.createOscillator();
    const level = audio.createGain();
    tone.frequency.value = 660;
    level.gain.setValueAtTime(.12, audio.currentTime);
    level.gain.exponentialRampToValueAtTime(.001, audio.currentTime + .6);
    tone.connect(level).connect(audio.destination);
    tone.start();
    tone.stop(audio.currentTime + .6);
  } catch {
    soundBlocked(true);   // the card on screen is what counts, and it says the sound is off
  }
}

// On the care card and on the bar every page shows: staff may be on any page when the browser keeps sound off
// (review of 6a5bf7f)
function soundBlocked(blocked) {
  for (const id of ['sound-blocked', 'sound-blocked-bar']) {
    const note = $(id);
    if (note) note.hidden = !blocked;
  }
}

// Any click lets the browser play sound: the note goes once it can
document.addEventListener('pointerdown', () => {
  if (chimeAudio?.state === 'suspended') chimeAudio.resume().then(() => soundBlocked(false)).catch(() => {});
}, {capture: true});

function renderCare(g) {
  const care = g?.care ?? null;
  stage.setCare(care, g?.kind === 'simulator');
  const card = $('care');
  card.hidden = !care;
  if (!care) {
    if (g) chimed.delete(g.id);   // a new concern later chimes again
    return;
  }
  const words = careWords(care, g);
  const more = (g.open ?? 1) > 1;   // the card shows the worst; They are OK answers every one
  card.dataset.stage = care.stage;
  $('care-title').textContent = words.title;
  $('care-note').textContent = (more ? `${words.note} ${g.open} concerns are open here, and They are OK answers them all.` : words.note)
    + staleWords(g);
  $('care-ok').textContent = more ? 'They are all OK' : 'They are OK';
  if (g.kind !== 'replay') chimeFor(g.id, care.stage);   // a recording's alarm is long past: it does not ring (B-034)
}

// While a wave is building up, three dots show how far it has got.
function renderListening(bursts) {
  const box = $('listening');
  box.hidden = !bursts;
  [...box.querySelectorAll('i')].forEach((dot, index) => { dot.dataset.on = String(index < bursts); });
}

const NARROW = window.matchMedia('(max-width: 62rem)');
NARROW.addEventListener?.('change', () => render());

function toast(text, ms = TOAST_MS) {
  const box = $('toast');
  box.textContent = text;
  box.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { box.hidden = true; }, ms);
}

const OCCUPANCY_WORDS = {occupied: 'Occupied', vacant: 'Vacant', unknown: 'Not sure'};

function renderRoomStatus(g) {
  const occupancy = g?.occupancy ?? {state: 'unknown'};
  const guest = hub?.guest ?? {};
  let advice = occupancy.state === 'occupied' ? 'Someone is in. Come back later.' : "Can't tell. Knock as usual.";
  if (guest.do_not_disturb) advice = 'Guest asked not to be disturbed.';
  else if (g?.care && g.care.stage !== 'remind') advice = 'Go and look now.';
  else if (guest.in_service) advice = 'Housekeeping is in the room.';
  else if (occupancy.state === 'vacant') advice = guest.make_up_room ? 'Looks empty and asked for cleaning. Knock first.' : 'Looks empty. Knock first.';
  else if (guest.make_up_room && occupancy.state === 'occupied') advice = 'Asked for cleaning. Waiting for the guest to go out.';
  const timer = hub?.demo_timer && g?.kind !== 'simulator' ? ' (demo timer)' : '';
  $('room-status-line').replaceChildren(document.createTextNode(`${OCCUPANCY_WORDS[occupancy.state]}${timer}`), Object.assign(document.createElement('span'), {textContent: advice}));
  $('guest-dnd').setAttribute('aria-pressed', String(Boolean(guest.do_not_disturb)));
  $('guest-mur').setAttribute('aria-pressed', String(Boolean(guest.make_up_room)));
  $('guest-service').setAttribute('aria-pressed', String(Boolean(guest.in_service)));
  $('guest-service').textContent = guest.in_service ? 'Done' : 'In service';
  $('guest-rented').setAttribute('aria-pressed', String(guest.rented !== false));
}

function renderWorth(g) {
  const open = g?.routines?.open ?? [];
  $('worth').hidden = !open.length;
  const lines = open.map((item) => ROUTINE_WORDS[item.what]?.(item) ?? 'Worth a look');
  const list = $('worth-list');
  if (list.dataset.lines !== lines.join('|')) {
    list.dataset.lines = lines.join('|');
    list.replaceChildren(...lines.map((line) => Object.assign(document.createElement('li'), {textContent: line})));
  }
}

function toggleGuest(key) {
  const change = {guest: {[key]: !hub?.guest?.[key]}};
  if (key === 'do_not_disturb' && change.guest[key]) change.guest.make_up_room = false;
  if (key === 'make_up_room' && change.guest[key]) change.guest.do_not_disturb = false;
  if (key === 'in_service' && !change.guest[key]) change.guest.make_up_room = false;
  return saveSettings(change);
}

function announce(entry) {
  if (entry.kind === 'gesture.wave') {
    stage.wave(entry.detail.track);
    toast(describe(entry));
  } else if (['service.light', 'service.curtain'].includes(entry.kind) && entry.detail.action !== 'arrived') {
    const sent = current()?.services.carried_out || (entry.kind === 'service.light' && current()?.lights?.online);
    toast(`${describe(entry)}${sent ? '' : ' (decided, not sent: nothing connected yet)'}`);
  }
}

function renderNotices(g) {
  const list = $('alerts');
  const alerts = g?.alerts ?? [];
  list.hidden = !alerts.length;
  if (list.dataset.keys !== alerts.map((a) => a.key).join('|')) {
    list.dataset.keys = alerts.map((a) => a.key).join('|');
    list.replaceChildren(...alerts.map((alert) => {
      const item = document.createElement('li');
      item.dataset.level = alert.level;
      return item;
    }));
  }
  alerts.forEach((alert, index) => {
    list.children[index].textContent = ALERT_TEXT[alert.key]?.(alert) ?? alert.key;
  });
}

function stop(label, value, done) {
  const element = Object.assign(document.createElement('div'), {className: done ? 'stop done' : 'stop'});
  element.append(Object.assign(document.createElement('b'), {textContent: value}), Object.assign(document.createElement('span'), {textContent: label}));
  return element;
}

function updateTitle(record) {
  const before = record.version_before ?? 'an unknown version';
  if (!record.frame_ms) return 'The gateway is restarting';
  const elapsed = duration(record.frame_ms - record.lost_ms);
  if (record.updated) return `Updated ${before} to ${record.version_after ?? 'a new version'} in ${elapsed}`;
  return `Restarted and back in ${elapsed}`;
}

function setUpdateCard(signature, build) {
  const card = $('update');
  card.hidden = false;
  if (card.dataset.signature === signature) return;
  card.dataset.signature = signature;
  card.replaceChildren(...build());
}

function updateHead(title, extra = []) {
  const head = Object.assign(document.createElement('div'), {className: 'update-head'});
  head.append(Object.assign(document.createElement('h2'), {textContent: title}), ...extra);
  return head;
}

function renderUpdate(g) {
  const card = $('update');
  const quietFor = g ? Date.now() - g.gateway.last_packet_ms : 0;
  const silent = g && !g.connected && g.gateway.last_packet_ms > 0 && g.kind !== 'replay' && hubLostMs === null && quietFor < UPDATE_WAIT_MS;
  const record = g?.restart;
  if (silent) {
    setUpdateCard('silent', () => {
      const count = Object.assign(document.createElement('span'), {className: 'count', id: 'silent-count'});
      return [updateHead('Waiting for the gateway', [count]), Object.assign(document.createElement('p'), {textContent: 'If it is updating, this takes about 2½ minutes.'})];
    });
    $('silent-count').textContent = clock(quietFor);
    return;
  }
  const now = g?.kind === 'replay' ? g.gateway.last_packet_ms : Date.now();
  if (record && record.lost_ms !== closedUpdate && (!record.frame_ms || now - record.frame_ms < UPDATE_SHOWN_MS)) {
    const span = (from, to) => (from !== null && to !== null ? seconds(Math.max(0, to - from)) : 'Waiting');
    setUpdateCard(`restart|${record.lost_ms}|${record.frame_ms}|${record.version_after}|${g.kind}`, () => {
      const stops = Object.assign(document.createElement('div'), {className: 'stops'});
      stops.append(stop('Restarting', span(record.lost_ms, record.booted_ms), record.booted_ms !== null),
        stop('Joining Wi-Fi', span(record.booted_ms, record.back_ms), record.back_ms !== null),
        stop('Finding the radar', span(record.back_ms, record.frame_ms), record.frame_ms !== null));
      const close = Object.assign(document.createElement('button'), {type: 'button', className: 'close'});
      close.setAttribute('aria-label', 'Close');
      close.append(icon('close'));
      close.addEventListener('click', () => {
        closedUpdate = record.lost_ms;
        renderUpdate(current());
      });
      return [updateHead(updateTitle(record)), stops, ...(record.frame_ms ? [close] : [])];
    });
    return;
  }
  card.hidden = true;
  card.dataset.signature = '';
}

function buildRate() {
  const chart = $('rate');
  const svg = document.createElementNS(SVG_NS, 'svg');
  svg.setAttribute('viewBox', `0 0 ${RATE_SECONDS * 10} ${RATE_HEIGHT}`);
  svg.setAttribute('preserveAspectRatio', 'none');
  svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', 'Radar updates received in each of the last 60 seconds');
  const goal = document.createElementNS(SVG_NS, 'line');
  const goalY = RATE_HEIGHT - RATE_HEIGHT * 10 / RATE_MAX;
  for (const [key, value] of Object.entries({x1: 0, x2: RATE_SECONDS * 10, y1: goalY, y2: goalY, class: 'goal'})) goal.setAttribute(key, value);
  rateBars = Array.from({length: RATE_SECONDS}, (_, index) => {
    const bar = document.createElementNS(SVG_NS, 'rect');
    bar.setAttribute('x', index * 10);
    bar.setAttribute('width', 8);
    bar.setAttribute('rx', 2);
    bar.append(document.createElementNS(SVG_NS, 'title'));
    svg.append(bar);
    return bar;
  });
  svg.append(goal);
  const caption = document.createElement('figcaption');
  caption.append(Object.assign(document.createElement('span'), {textContent: '1 minute ago'}), Object.assign(document.createElement('span'), {textContent: 'Dashed line: 10 each second'}), Object.assign(document.createElement('span'), {textContent: 'Now'}));
  chart.append(svg, caption);
}

function renderRate() {
  rateBars.forEach((bar, index) => {
    const count = rate[index];
    const height = count === null ? 0 : Math.max(2, Math.min(count, RATE_MAX) / RATE_MAX * RATE_HEIGHT);
    bar.setAttribute('y', RATE_HEIGHT - height);
    bar.setAttribute('height', height);
    bar.dataset.low = count !== null && count < 8;
    bar.firstChild.textContent = count === null ? 'No data' : `${count} updates, ${RATE_SECONDS - index} s ago`;
  });
  const g = current();
  $('now-rate').textContent = g?.connected ? g.link.fps_10s.toFixed(1) : '–';
}

function renderRecent() {
  const seen = new Set();
  const notable = timeline.filter((e) => !QUIET_EVENTS.has(e.kind)).reverse()
    .filter((e) => !seen.has(describe(e)) && seen.add(describe(e))).slice(0, 4);
  $('recent').replaceChildren(...(notable.length ? notable.map((entry) => {
    const item = document.createElement('li');
    item.dataset.kind = eventGroup(entry.kind);
    item.append(Object.assign(document.createElement('time'), {textContent: today(entry.t_ms) ? time(entry.t_ms).slice(0, 5) : day(entry.t_ms)}),
      Object.assign(document.createElement('span'), {textContent: describe(entry)}));
    return item;
  }) : [Object.assign(document.createElement('li'), {className: 'empty', textContent: 'Nothing yet.'})]));
}

// History reads the Hub's store, filtered there, so "Things to check" reaches past the last few hundred events, most
// of them people walking about (UI review, 11/21: a real room's alerts were gone within hours)
async function loadEvents(earlier = false) {
  const asked = selected;
  const filter = $('event-filter').value;
  if (!asked) return;
  // the last asked for is what is shown: an earlier page answered after Show latest went into the latest page,
  // 1000 ids missing between (review 22C)
  const of = `${asked}|${filter}`;
  if (earlier && (of !== eventsOf || !eventsPaged)) return;   // nothing earlier of this group to show yet
  const ask = ++eventsAsked;
  // the latest asked for, behind: what comes meanwhile is kept apart and joined once its page is here. Behind until it
  // came, an alarm of the wait was let go (review 25C); joined at once, a failed ask left it after an old page,
  // 200 events missing between (review 26C)
  if (of !== eventsOf) {
    // another group, or room, from now: its list starts empty, events of it that come meanwhile go in, and there is
    // nothing earlier to show until its first page is here. Changed when the answer came, the alarms of the wait
    // were dropped and an earlier page of the last group was asked for in this one (reviews 23C and 24C)
    events = [];
    eventsBehind = false;
    eventsOf = of;
    eventsPaged = false;
    $('events-earlier').hidden = $('events-latest').hidden = true;
    renderEvents();
  }
  // what came while behind is kept for this room and group, whichever ask of them brings the latest page: kept for
  // whichever answer came next, another room's alarm was joined to this one's list (review 27C); kept for one
  // ask alone, Show latest again let go an alarm not yet in the store (review 28C)
  if (eventsCaught?.of !== of) eventsCaught = null;
  const query = new URLSearchParams({gateway: asked, limit: EVENTS_PAGE, skip: 'zone.state'});
  if (filter !== 'all') query.set('group', filter);
  if (earlier && events.length) query.set('before_id', events[0].id);
  let rows = null;
  try {
    const response = await fetch(`/api/timeline?${query}`);
    if (response.ok && ask === eventsAsked && asked === selected && filter === $('event-filter').value) rows = await response.json();
  } catch { /* as if it had not been asked */ }
  if (ask !== eventsAsked) return;   // a later ask has the list
  if (rows === null || of !== eventsOf) return;   // failed: the list as it was, still behind, what came kept
  eventsPaged = true;
  const caught = !earlier && eventsCaught?.of === of ? eventsCaught.list : [];
  if (!earlier) eventsCaught = null;
  const last = rows.at(-1)?.id ?? 0;   // what came over the socket while this was asked for stays (third review)
  const after = earlier ? [] : [...events, ...caught].filter((e) => e.id > last);
  const seen = new Set();
  events = earlier ? [...rows, ...events] : [...rows, ...after].filter((e) => !seen.has(e.id) && seen.add(e.id));
  if (!earlier) eventsBehind = false;
  const over = events.length > EVENTS_KEPT;
  if (over && earlier) {
    // further back, the newest go: page after page of Show earlier grew the list and the table past EVENTS_KEPT
    // (review 19B); Show latest brings them back, and those not yet in the store with it: let go, an alarm
    // seen at the top of the list was gone after Show latest (review 29C)
    keepForLatest(of, events.slice(EVENTS_KEPT));
    events = events.slice(0, EVENTS_KEPT);
    eventsBehind = true;
  } else if (over) {
    events = events.slice(-EVENTS_KEPT);   // the latest with what came meanwhile: the oldest go, for Show earlier
  }
  $('events-earlier').hidden = rows.length < EVENTS_PAGE && !(over && !earlier);
  $('events-latest').hidden = !eventsBehind;
  renderEvents();
}

function shownInEvents(entry) {
  const filter = $('event-filter').value;
  return entry.kind !== 'zone.state' && (filter === 'all' || eventGroup(entry.kind) === filter);
}

function eventRow(entry) {
  const row = document.createElement('tr');
  row.dataset.kind = eventGroup(entry.kind);
  row.append(Object.assign(document.createElement('td'), {textContent: today(entry.t_ms) ? time(entry.t_ms) : `${day(entry.t_ms)}, ${time(entry.t_ms)}`}),
    Object.assign(document.createElement('td'), {textContent: describe(entry)}));
  return row;
}

function renderEvents() {
  const rows = events.filter(shownInEvents).slice().reverse();
  $('events-empty').hidden = rows.length > 0;
  $('event-rows').replaceChildren(...rows.map(eventRow));
}

// One more event as it happens: its row at the top, and no more than EVENTS_KEPT kept. The list grew all night and the
// whole table was made again for each one (review of 11/23, B-077); Show earlier brings back what went.
const EVENTS_KEPT = 1000;

// Events kept apart for Show latest, of one room and group: by id, once each, the newest EVENTS_KEPT.
function keepForLatest(of, entries) {
  if (eventsCaught?.of !== of) eventsCaught = {of, list: []};
  const seen = new Set();
  eventsCaught.list = [...eventsCaught.list, ...entries].sort((a, b) => a.id - b.id)
    .filter((e) => !seen.has(e.id) && seen.add(e.id)).slice(-EVENTS_KEPT);
}

function addEvent(entry) {
  if (eventsBehind) {   // showing earlier ones: the newest are for Show latest, not this end of the list
    // and kept for it: one not yet in the store, a write of it failing for now, is not on the page Show latest reads
    keepForLatest(eventsOf, [entry]);
    return;
  }
  events.push(entry);
  if (events.length > EVENTS_KEPT) {
    events.splice(0, events.length - EVENTS_KEPT);
    $('events-earlier').hidden = false;
  }
  if (page !== 'history') return;
  const body = $('event-rows');
  body.prepend(eventRow(entry));
  while (body.children.length > EVENTS_KEPT) body.lastElementChild.remove();
  $('events-empty').hidden = true;
}

function facts(rows) {
  const list = Object.assign(document.createElement('dl'), {className: 'facts'});
  list.append(...rows.flatMap(([name, value]) => [Object.assign(document.createElement('dt'), {textContent: name}),
    Object.assign(document.createElement('dd'), {textContent: value})]));
  return list;
}

const STATE_WORDS = {online: 'Working', connecting: 'Connecting', offline: 'Not connected', stale: 'Gone quiet', unknown: 'Not sure'};

// Heights land on lines range / 8 apart, or range / 16 with the tall profile, so how far off sitting, the floor and a
// raised hand can be told apart depends on how high the radar is: postures.py and gestures.py work these out the same way.
const HEIGHT_GRID = {'fine-tall': 16, 'near-tall': 16};
// The height rules take the radar this much lower than it is, as they were tuned (state.py RULES_LOW_M).
const RULES_LOW_M = .17;
function heightReach(radarM, grid) {
  const posture = Math.max(grid * (radarM - .9), 2.8);
  const hand = 2 * grid * (radarM - 1.28);
  return hand > 2 ? `Sitting and the floor within ${posture.toFixed(1)} m, a hand over the head within ${hand.toFixed(1)} m`
    : `Sitting and the floor within ${posture.toFixed(1)} m`;
}

// The radar's own account of its frame (TI's stats): chirping, then working the frame out, then sending it, all within
// the frame. What is left over says how much faster frames could come.
const CHIRPS_MS = 12.8;   // 32 bursts 400 us apart
function radarTime(status) {
  if (!status?.processing_us) return 'Not reported';
  const working = status.processing_us / 1000, sending = status.sending_us / 1000;
  return `${CHIRPS_MS} ms sensing, ${working.toFixed(1)} ms working out, ${sending.toFixed(1)} ms sending, of ${status.frame_ms ?? 100}`;
}

function deviceDetail(g) {
  const gw = g?.gateway;
  const radar = g?.radar;
  const health = gw?.health ?? {};
  const known = (value) => value ?? 'Not sure';
  switch (device) {
    case 'radar': return {title: 'Radar', kind: 'TI IWRL6432BOOST', note: 'Senses movement in the room. It works out positions on the chip and uses no camera.', rows: [['Status', STATE_WORDS[radar?.state] ?? 'Not sure'],
      ['Updates', radar ? `${radar.fps.toFixed(1)} each second` : 'Not sure'], ['Last update', radar?.frame_age_ms != null ? `${seconds(radar.frame_age_ms)} ago` : 'None yet'], ['Serial speed', known(radar?.status?.baud)],
      ['Range steps', !radar?.status ? 'Not sure' : radar.status.profile === 'near-tall' ? 'Near, about 6.5 cm, out to 4 m'
        : radar.status.profile?.startsWith('fine') ? 'Fine, about 10 cm, out to 5 m' : 'Standard, about 20 cm'],
      ['Height steps', !radar?.status ? 'Not sure' : HEIGHT_GRID[radar.status.profile] === 16 ? '32, the finest it can' : '16'],
      ['Points, busiest frame', radar?.status?.points_peak == null ? 'Not reported' : `${radar.status.points_peak} of 100`],
      ['Radar\'s own time, slowest frame', radarTime(radar?.status)],
      ['Heights', heightReach((stage.radar.height ?? 1.63) - RULES_LOW_M, HEIGHT_GRID[radar?.status?.profile] ?? 8)]]};
    case 'radio': return {title: g?.nodes?.radar?.name ?? 'Radio board', kind: 'Seeed XIAO nRF52840', note: 'Sits next to the radar and passes what it sees to the gateway over Bluetooth.', rows: [['Lost, last minute', g ? g.link.drops_60s : 'Not sure'], ['Reconnects, last minute', g ? g.link.attempts_60s : 'Not sure'],
      ['Bluetooth MTU', radar?.diag?.mtu || 'Not sure'], ['Sequence gaps', known(radar?.diag?.node_seq_gaps)], ['Parse errors', known(radar?.status?.parse_errors)], ['Serial errors', known(radar?.status?.uart_errors)]]};
    case 'gateway': return {title: g?.board?.name ?? 'Gateway', kind: 'nRF7002 DK', note: 'Collects everything over Bluetooth and sends it here over Wi-Fi. From 0.3.0 it sends a health report to Memfault every hour, and whenever one is started by hand.', rows: [['Software', gw?.version ?? (gw?.version_state === 'waiting' ? 'Asking' : 'Not reported')],
      ['Software state', gw?.confirmed === null || !gw ? 'Not reported' : gw.confirmed ? 'Permanent' : 'On trial'], ['Running for', gw?.boot_id == null ? 'Not sure' : uptime(gw.uptime_ms)], ['Restarts seen', gw?.restarts ?? 'Not sure'], ['Address', g?.address || 'Searching'], ['Build', gw?.build_id ?? 'Not reported']]};
    case 'light': {
      const light = g?.light;
      const lights = g?.lights;
      const ack = light?.last_ack;
      return {title: g?.nodes?.light?.name ?? 'Light node', kind: 'Seeed XIAO nRF52840 with a WS2812B strip', note: 'Drives the light strip. It takes each command from the gateway over Bluetooth and answers that it was shown.',
        rows: [['Status', lights?.online ? 'Connected' : light?.state === 'online' ? 'Connected, not answering yet' : 'Not connected'],
          ['Showing', lights?.online ? stripShows(lights, 'Off', 'A scene from the Lights page') : 'Not sure'], ['Last command', ack ? `${ack.result === 0 ? 'Shown' : `Refused (${ack.result})`}, ${moment(ack.t_ms)}` : 'None yet'],
          ['Bluetooth MTU', light?.diag?.mtu || 'Not sure'], ['Messages from it', known(light?.diag?.packets_rx)], ['Times connected', known(light?.diag?.link_epoch)]]};
    }
    case 'speaker': {
      const voice = hub?.voice;
      const node = voice?.node;
      return {title: hub?.speaker_name ?? 'Speaker', kind: 'Seeed XIAO nRF52840 Sense with a speaker', note: 'The voice assistant\'s speaker and microphone. It talks to the gateway over Bluetooth, and its sound goes through the gateway to this computer. More on the Voice page.',
        rows: [['Status', !voice?.enabled ? 'Voice assistant off' : node?.connected ? 'Connected' : node?.error ? `Not connected: ${node.error}` : 'Not found'],
          ['Link', node?.port ?? 'Not sure'], ['Bluetooth MTU', g?.speaker?.diag?.mtu || 'Not sure'], ['Frames from it', g?.speaker?.diag?.packets_rx ?? 'Not sure'], ['Speaker', node?.speaker_ok == null ? 'Not sure' : node.speaker_ok ? 'Ready' : 'Not working'],
          ['Microphone', node?.mic_ok == null ? 'Not sure' : node.mic_ok ? 'On' : 'Not working'], ['Volume', node?.volume == null ? 'Not sure' : `${node.volume}%`],
          ['Sound gaps', known(node?.underruns)]]};
    }
    default: return {title: 'This computer', kind: 'FallSentry Hub', note: 'Records everything and works out the areas. Room positions stay on this computer.', rows: [['Messages', gw?.packets ?? 'Not sure'], ['Gaps', gw?.gaps ?? 'Not sure'],
      ['Repeats', gw?.duplicates ?? 'Not sure'], ['Rejected', gw?.invalid ?? 'Not sure'], ['Queue drops', known(health.queue_drops)], ['Wi-Fi errors', known(health.wifi_errors)]]};
  }
}

function renderDetail(g) {
  const detail = deviceDetail(g);
  const parts = [Object.assign(document.createElement('p'), {className: 'detail-title', textContent: detail.title}),
    Object.assign(document.createElement('p'), {className: 'detail-kind', textContent: detail.kind}),
    Object.assign(document.createElement('p'), {className: 'detail-note', textContent: detail.note}), facts(detail.rows)];
  if (device === 'gateway' && history.length) {
    const box = Object.assign(document.createElement('section'), {className: 'history'});
    const list = document.createElement('ol');
    list.append(...history.slice(0, 3).map((entry) => {
      const item = document.createElement('li');
      item.append(Object.assign(document.createElement('time'), {textContent: moment(entry.t_ms)}),
        Object.assign(document.createElement('span'), {textContent: describe(entry)}));
      return item;
    }));
    box.append(Object.assign(document.createElement('h4'), {textContent: 'Software history'}), list);
    parts.push(box);
  }
  $('device-detail').replaceChildren(...parts);
}

function renderDevices(g) {
  const radar = radarState(g);
  // A XIAO nobody has certified is connected: nothing it sends is used (boards.py)
  const uncertified = (found) => found && !found.certified ? {tone: 'warn', word: 'Not certified'} : null;
  const states = {radar: uncertified(g?.nodes?.radar) ?? radar, radio: {...(uncertified(g?.nodes?.radar) ?? radar), name: g?.nodes?.radar?.name},
    gateway: {...(g?.connected ? {tone: 'good', word: 'Working'} : {tone: 'down', word: 'Not reachable'}), name: g?.board?.name},
    hub: hubLostMs === null ? {tone: 'good', word: 'Working'} : {tone: 'down', word: 'Not responding'}};
  beads.update(states, device);
  const voice = hub?.voice;
  const more = {
    light: {...(uncertified(g?.nodes?.light) ?? (g?.lights?.online ? {tone: 'good', word: 'Working'} : g?.connected ? {tone: 'down', word: 'Not connected'} : {tone: 'down', word: 'Not sure'})),
      name: g?.nodes?.light?.name},
    speaker: {...(!voice?.enabled ? {tone: 'warn', word: 'Off'} : voice?.node?.connected ? {tone: 'good', word: 'Working'}
      : voice?.node?.error?.includes('not certified') ? {tone: 'warn', word: 'Not certified'} : {tone: 'down', word: 'Not found'}),
      name: hub?.speaker_name ?? undefined},
  };
  branch.update(more, device);
  // The boards connected now: each gateway's own, the nodes it has, and the speaker the assistant has open
  const here = new Set();
  for (const x of hub?.gateways ?? []) {
    if (x.kind !== 'gateway' || !x.connected || !x.board) continue;
    here.add(x.board.id);
    for (const found of Object.values(x.nodes ?? {})) if (found) here.add(found.id);
  }
  const speaker = voice?.node?.connected && hub?.boards?.find((b) => b.kind === 'speaker' && b.name === hub.speaker_name);
  if (speaker) here.add(speaker.id);
  boardsCard.show(hub?.boards, here);
  const sum = $('devices-sum');
  const issues = [radar, states.gateway, ...(g?.kind === 'gateway' ? [more.light] : []), ...(voice?.enabled ? [more.speaker] : [])]
    .filter((s) => s.tone !== 'good').length;
  sum.dataset.tone = issues ? 'warn' : 'good';
  sum.textContent = g?.kind === 'replay' ? 'Showing a recording' : issues ? 'Something needs a look' : 'Everything is connected';
  renderDetail(g);
  renderRate();
  renderUpdatePanel();
}

const UPDATE_WORDS = {checking: 'Checking the file', connecting: 'Reaching the gateway by Bluetooth', sending: 'Sending', marking: 'Asking it to try the new software',
  restarting: 'Restarting. The room is unseen for about 2½ minutes', done: 'Updated', failed: 'Not updated'};

async function loadImages() {
  const asked = selected;
  if (!asked || asked === REPLAY_TAB) return;
  const response = await fetch(`/api/updates/${encodeURIComponent(asked)}/images`);
  if (!response.ok || asked !== selected) return;
  const images = await response.json();
  const usable = images.filter((image) => !image.problem);
  $('update-image').replaceChildren(...usable.map((image) => new Option(
    `${image.version}${image.name === image.version ? '' : `, ${image.name}`}, ${(image.bytes / 1e6).toFixed(2)} MB`, image.name)));
  renderUpdatePanel();
}

function renderUpdatePanel() {
  const update = hub?.update ?? {stage: 'idle'};
  const state = update.proof && ['done', 'failed'].includes(update.stage) ? {stage: 'idle'} : update;  // a safety test updated nothing
  const running = !['idle', 'done', 'failed'].includes(state.stage) || Boolean(hub?.software?.job);
  $('update-panel').hidden = selected === REPLAY_TAB;
  $('update-start').disabled = running || !$('update-image').options.length;
  $('update-image').disabled = running;
  const bar = $('update-bar');
  bar.hidden = state.stage !== 'sending';
  if (state.total) $('update-fill').style.width = `${Math.round(state.sent / state.total * 100)}%`;
  const words = state.stage === 'idle' ? ($('update-image').options.length ? '' : 'No signed software found on this computer.')
    : `${UPDATE_WORDS[state.stage]}${state.stage === 'sending' ? ` ${Math.round(state.sent / state.total * 100)}%` : ''}${state.version ? ` (${state.version})` : ''}${state.error ? `. ${state.error}` : ''}${state.unchecked ? `. ${state.unchecked}` : ''}`;
  $('update-note').textContent = words;
}

async function startUpdate() {
  const {ok, detail} = await postConfirmed('/api/updates/start',
    {gateway: selected, image: $('update-image').value, allow_older: $('update-older').checked});
  if (!ok && detail !== null) $('update-note').textContent = detail || 'The update could not start.';
}

function selectDevice(id) {
  device = id;
  renderDevices(current());
}

function renderLater() {
  const row = (glyph, name) => {
    const item = document.createElement('li');
    const token = document.createElement('i');
    token.className = 'token';
    token.append(icon(glyph));
    item.append(token, Object.assign(document.createElement('span'), {textContent: name}));
    return item;
  };
  $('later').replaceChildren(row('curtain', 'Curtains'), row('bed', 'Bed sensor'), row('bathroom', 'Bathroom sensor'), row('door', 'Door sensor'));
}

// Each part on its own, the care card and bar first: one part that throws must not stop the rest (third review, 11/21:
// the Ready panel threw on every state, and every part after it stopped)
function safely(part, ...args) {
  try {
    part(...args);
  } catch (error) {
    console.error(error);
  }
}

// Recordings older than the days kept, waiting for a yes before they go (the user, 11/25: "删除前询问hub是否要删除")
function recordingsDueWords(due) {
  const one = due.files === 1;
  const gb = due.bytes / 1024 ** 3;
  const amount = gb >= 1 ? `${gb.toFixed(1)} GB` : `${Math.max(1, Math.round(due.bytes / 1024 ** 2))} MB`;
  return `${due.files} ${one ? 'recording is' : 'recordings are'} older than ${due.days} days (${amount}). `
    + `Delete ${one ? 'it' : 'them'}? Kept, recordings still give way, the oldest first, when they reach their space limit `
    + '(Settings, Privacy).';
}

let answeringDue = false;

function renderRecordingsDue() {
  const due = hub?.recordings_due;
  const banner = $('recordings-due');
  banner.hidden = !due;
  if (!due) return;
  $('recordings-due-words').textContent = recordingsDueWords(due);
  $('recordings-due-delete').disabled = $('recordings-due-keep').disabled = answeringDue;
}

async function answerRecordingsDue(action) {
  const due = hub?.recordings_due;
  if (!due || answeringDue) return;
  answeringDue = true;
  renderRecordingsDue();
  try {
    const reply = await fetch('/api/recordings/due', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({action, token: due.token, stop_asking: $('recordings-due-stop').checked})});
    if (reply.status === 409) toast('The old recordings changed since they were shown. Look again in a moment.');
    else if (!reply.ok) toast('FallSentry Hub did not take that. Try again in a moment.');
    else if (action === 'delete') toast(`${(await reply.json()).deleted} old recordings deleted.`);
    else toast('Every recording is kept from now on.');
  } catch {
    toast('FallSentry Hub is not responding. Try again in a moment.');
  } finally {
    answeringDue = false;
  }
}

function render() {
  const g = current();
  safely(renderCare, g);
  safely(renderCareBar);
  safely(announceCare, g);
  safely(renderSources);
  safely(showWake, hub?.voice);
  safely(() => volume.show(hub?.voice));
  safely(() => safetyBanner.show(hub?.safety,
    radarSummary((hub?.gateways ?? []).filter((g) => g.kind === 'gateway').map((g) => g.radar_running ?? 'unknown'))));
  safely(() => power.show(hub?.safety));
  safely(renderRecordingsDue);
  safely(renderNotices, g);
  safely(renderZones, g);
  safely(renderSoon, g);
  safely(renderSay, g);
  safely(renderUpdate, g);
  safely(renderRecent);
  safely(renderReady);
  loadMorning().catch(() => { morningFor = ''; });   // the Hub away: tried again on the next state
  safely(renderRoomStatus, g);
  safely(renderWorth, g);
  safely(() => renderDrill(myDrill()));
  safely(() => {
    stage.setDevices(g?.services);
    stage.setLights(g?.lights?.command ?? null);
    stage.setReach(REACH_M[g?.radar?.status?.profile] ?? null);
  });
  if (hub) $('room-name').textContent = hub.room_name;
  if (page === 'devices') safely(renderDevices, g);
  if (page === 'software') safely(() => softwarePage.show(hub));
  if (page === 'settings') safely(() => settingsPage.report(hub));
  if (page === 'lights') safely(() => lightsPage.show(hub));
}

// What each kind of area changes, beside the choice: since 11/21 nobody inside a Sofa area counts as on the floor, and
// the first one drawn covered most of the room (UI review, 11/21)
const ZONE_RULES = {
  bed: 'Lying here reads as lying in bed. A night in bed that runs long, or lying very still by day, is asked about and then staff are told (Settings, Beds and sofas). On the floor beside it is still an alarm.',
  sofa: 'A reminder to get up after a long sit, and lying very still by day is asked about. Inside a sofa area nobody counts as on the floor, so a fall here raises no floor alarm. Draw it around the sofa only.',
  seat: 'Marks where someone sits. Sitting still here is no concern. On the floor beside it is still an alarm.',
  bathroom: 'The radar does not see through its door, so a visit is someone gone in and not out. A long visit can be flagged (Settings, Routines).',
  door: 'Someone lost here is taken as gone out. Going out at night can be flagged (Settings, Routines).',
  path: 'Marks a way through the room.',
  curtain: 'A wave here opens or closes the curtains, once curtains are connected.',
  other: 'Shown on Home when someone is there.',
};
const SOFA_M2 = 4;   // a three-seat sofa and the floor just around it

function renderZoneForm() {
  const zone = editor.selected;
  const kind = zone?.kind ?? $('zone-kind').value;
  $('zone-rule').textContent = zone ? ZONE_RULES[kind] ?? '' : '';
  const size = zone ? Math.abs((zone.x1 - zone.x0) * (zone.y1 - zone.y0)) : 0;
  $('zone-big').hidden = !(zone && kind === 'sofa' && size > SOFA_M2);
  $('zone-big').textContent = `This sofa area is ${size.toFixed(1)} m², more than a sofa. A fall anywhere inside it raises no floor alarm.`;
  $('zone-fields').disabled = !zone;
  for (const [id, key] of [['zone-name', 'name'], ['zone-kind', 'kind'], ['zone-x0', 'x0'], ['zone-x1', 'x1'], ['zone-y0', 'y0'], ['zone-y1', 'y1']]) {
    const field = $(id);
    if (document.activeElement !== field) field.value = zone?.[key] ?? '';
  }
  $('zone-save').disabled = !editor.dirty;
  $('zone-discard').hidden = !editor.dirty;
  // a draft over a layout saved again elsewhere says so, rather than only that it has changes (review C5-11, B-080)
  $('zone-status').textContent = editor.dirty && ![CHANGED_ELSEWHERE, BEGUN_BEFORE_READ, STILL_READING].includes(zoneNote)
    ? 'You have changes to save.' : zoneNote;
  const share = zone ? seenShare(zone, radarView(stage.outline, stage.radar)) : 1;
  $('zone-view').hidden = share >= PARTLY_SEEN;
  $('zone-view').textContent = `Only ${Math.round(share * 100)}% of this area is in the radar's view.`;
  renderRestore();
}

// Going back replaces the draft, so it waits until the draft is saved or undone.
function renderRestore() {
  const chosen = $('zone-versions').selectedOptions[0];
  $('zone-restore').disabled = !chosen || chosen.dataset.inUse === 'true' || editor.dirty;
  $('zone-template').disabled = editor.dirty;
}

async function loadLayouts(note) {
  let versions;
  try {
    const response = await fetch(`${ROOM_API}/versions`);
    if (!response.ok) throw new Error('not read');
    versions = await response.json();
  } catch {
    // the older layouts shown stay until the Hub answers: cleared, the one there went (review P2B, B-082)
    zoneNote = note;
    renderZoneForm();
    return;
  }
  const picker = $('zone-versions');
  picker.replaceChildren(...versions.slice().reverse().map((v) => {
    const label = `${moment(v.saved_ms)}, ${areaCount(v.zones)}`;
    const option = new Option(v.in_use ? `${label} (in use)` : label, v.version);
    option.dataset.inUse = v.in_use;
    return option;
  }));
  picker.disabled = !versions.length;
  const inUse = versions.find((v) => v.in_use);
  if (inUse) picker.value = inUse.version;
  zoneNote = note;
  renderZoneForm();
}

// Unsaved changes wait here until the person comes back to them.
async function openEditor() {
  const asked = ++layoutReads;
  let layout;
  try {
    const response = await fetch(`${ROOM_API}/layout`);
    if (!response.ok) throw new Error('not read');
    layout = await response.json();
  } catch {
    // said under the areas, and the editor not shown on nothing (review C5-13, B-082)
    zoneNote = NOT_ANSWERING;
    renderZoneForm();
    return false;
  }
  // read again since: that read is the newer, and this answer, come after it, took a known clash for none (review
  // P2E, B-080)
  if (asked !== layoutReads) return null;
  latestLayout = layout.version;
  if (page !== 'areas') return true;
  if (!editor.dirty) {
    editor.load(layout.zones, pickedZone);
    draftFrom = layout.version;
  } else if (draftFrom == null) {
    // a draft begun before any saved areas were read is from none of them: saving it asks first (review
    // P2G, B-080: taken for one from this version, it was saved over it)
    draftFrom = BEGUN_UNREAD;
  }
  editor.show(pickedZone);
  pickedZone = null;
  // a draft begun from a layout saved over since says so: saved, it puts back what was changed elsewhere (review
  // C5-11, B-080)
  await loadLayouts(editor.dirty && draftFrom === BEGUN_UNREAD ? BEGUN_BEFORE_READ
    : editor.dirty && draftFrom !== layout.version ? CHANGED_ELSEWHERE
    : layout.version ? 'All changes saved.' : 'This is the sample room.');
  return true;
}

// A page whose reads the Hub did not answer is opened again once it answers; one that opened is left as it is, its
// drafts with it (review C5-13, B-082: opened while the Hub was away, a page stayed empty or "Checking..." for good).
// Each opening numbered: only the last one's answer says whether the page shown was read, and one made stale (null)
// says nothing: an older failure, come after the page was read, had it opened again (review P2C, B-082).
function remember(opening) {
  const at = page;
  const opened = ++openings;
  failedPage = null;
  const failed = () => { if (opened === openings && page === at) failedPage = at; };
  Promise.resolve(opening).then((ok) => { if (ok === false) failed(); }, failed);
}

function setPage(next) {
  const leaving = page;
  page = PAGES.includes(next) ? next : 'home';
  const onStage = ['home', 'areas', 'room'].includes(page);
  const drawing = page === 'areas' || page === 'room';
  $('main').dataset.page = page;
  for (const link of document.querySelectorAll('.rail a[data-page]')) {
    if (link.dataset.page === page) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  $('stage').hidden = !onStage;
  $('side-home').hidden = page !== 'home';
  $('side-areas').hidden = page !== 'areas';
  $('side-room').hidden = page !== 'room';
  $('say').hidden = $('views').hidden = $('stage-note').hidden = drawing;
  $('page-devices').hidden = page !== 'devices';
  $('page-software').hidden = page !== 'software';
  $('page-lights').hidden = page !== 'lights';
  $('page-voice').hidden = page !== 'voice';
  $('page-history').hidden = page !== 'history';
  $('page-settings').hidden = page !== 'settings';
  stage.setActive(onStage);
  stage.setGrid(drawing);
  stage.setFieldStrength(page === 'room');
  if (leaving === 'areas' && page !== 'areas') editor.hide();
  if (leaving === 'room' && page !== 'room') {
    roomPage.close();
    showConfirmedRoom();
  }
  if (leaving === 'lights' && page !== 'lights') lightsPage.close();
  if (leaving === 'voice' && page !== 'voice') voicePage.close();
  if (drawing) stage.setView('plan');
  else if (leaving === 'areas' || leaving === 'room') stage.setView(view);
  if (page === 'areas') remember(openEditor());
  if (page === 'room') remember(roomPage.open());
  if (page === 'settings') remember(settingsPage.open());
  if (page === 'devices') loadDevices();
  if (page === 'history') {
    loadRecordings();
    loadEvents();
  }
  if (page === 'software') remember(softwarePage.open());
  if (page === 'lights') remember(lightsPage.open());
  if (page === 'voice') remember(voicePage.open());
  render();
  renderEvents();
}

function showHistoryTab(name) {
  for (const tab of ['events', 'alerts', 'activity', 'recordings']) {
    $(`tab-${tab}`).setAttribute('aria-selected', String(tab === name));
    $(`panel-${tab}`).hidden = tab !== name;
  }
  if (name === 'activity') activity.load();
  if (name === 'alerts') loadAlerts();
}

// History, Alerts: one row for each check-in or alarm, with how fast it was answered (SEC-03; UI review, 11/21)
const CONCERN_WHAT = {care: 'Not moving', voice: 'Asked for help out loud', sleep: 'A long night in bed', still: 'Very still in bed or on the sofa',
  sudden: 'Went down suddenly in bed or on the sofa', night: 'Up in the night, not back in bed'};
const ENDED = {moving: 'Moved again', upright: 'Got up', someone_there: 'Someone came', acknowledged: 'Someone checked', waved: 'Waved',
  left: 'Left the room', off: 'Turned off', got_up: 'Got up', back_in_bed: 'Back in bed', morning: 'Morning came', said_fine: 'Said they are fine',
  on_sofa: 'On the sofa', in_bed: 'In bed', ok: 'Dealt with', area_gone: 'Area changed'};
let alertRows = [];

function clearAlerts() {
  alertRows = [];
  $('alert-rows').replaceChildren();
  $('alerts-sum').textContent = 'Each time FallSentry asked after someone or raised the alarm, and how fast someone answered.';
  $('alerts-empty').hidden = true;
  $('alerts-csv').disabled = true;
}

function concernWhat(c) {
  const what = c.rule === 'care' && c.floor ? 'On the floor' : CONCERN_WHAT[c.rule] ?? c.rule;
  return c.name ? `${what} (${c.name})` : what;
}

function concernRow(c) {
  const after = (ms) => (ms == null ? '' : span(Math.max(0, Math.round((ms - c.since_ms) / 1000))));
  const from = c.alarm_ms ?? c.asked_ms;
  const ended = c.end_ms == null ? 'Still open' : `${ENDED[c.reason] ?? c.reason}${c.by ? ` (${c.by})` : ''}`;
  const notes = [c.said_fine && 'said they were fine', c.waved && 'waved', c.called_again && 'called again', c.told > 1 && `alarm raised ${c.told} times`].filter(Boolean);
  return {began: `${today(c.since_ms) ? '' : `${day(c.since_ms)}, `}${time(c.since_ms).slice(0, 5)}`, what: concernWhat(c) + (notes.length ? `; ${notes.join(', ')}` : ''),
    asked: after(c.asked_ms), alarm: after(c.alarm_ms), ended, answered: c.end_ms == null || from == null ? '' : span(Math.max(0, Math.round((c.end_ms - from) / 1000)))};
}

async function loadAlerts() {
  // only the last ask's answer: one asked before the room was chosen again (the replay let go of is the same room)
  // came after, and put its alarms back (review of P3Q)
  const asked = selected;
  if (!asked) return;
  const ask = ++alertsAsked;
  let response;
  try {
    response = await fetch(`/api/incidents?gateway=${encodeURIComponent(asked)}&days=${$('alerts-days').value}`);
  } catch {
    return;   // what was shown stays (review C5-13, B-082)
  }
  if (!response.ok || asked !== selected || ask !== alertsAsked) return;
  const concerns = await response.json();
  if (asked !== selected || ask !== alertsAsked) return;
  alertRows = concerns.map(concernRow);
  const alarms = concerns.filter((c) => c.alarm_ms != null);
  const answered = alarms.filter((c) => c.end_ms != null).map((c) => (c.end_ms - c.alarm_ms) / 1000).sort((a, b) => a - b);
  $('alerts-sum').textContent = !concerns.length ? 'Each time FallSentry asked after someone or raised the alarm, and how fast someone answered.'
    : `${concerns.length} check-in${concerns.length === 1 ? '' : 's'}, ${alarms.length} of them an alarm.${answered.length ? ` Half of the alarms were answered within ${span(Math.round(answered[Math.floor((answered.length - 1) / 2)]))}, the slowest in ${span(Math.round(answered.at(-1)))}.` : ''}`;
  $('alerts-empty').hidden = concerns.length > 0;
  $('alerts-csv').disabled = !concerns.length;
  $('alert-rows').replaceChildren(...alertRows.map((r, i) => {
    const row = document.createElement('tr');
    for (const [key, number] of [['began', false], ['what', false], ['asked', true], ['alarm', true], ['ended', false], ['answered', true]]) {
      row.append(Object.assign(document.createElement('td'), {textContent: r[key], className: number ? 'number' : ''}));
    }
    const watch = Object.assign(document.createElement('button'), {type: 'button', className: 'button', textContent: 'Watch'});
    watch.title = 'Play the recording from half a minute before';
    // From when they stopped, but no more than a minute before it asked: for a long night in bed that was hours earlier
    const c = concerns[i];
    watch.addEventListener('click', () => watchMoment(asked, Math.max(c.since_ms, (c.asked_ms ?? c.alarm_ms ?? c.since_ms) - 60_000)));
    const cell = document.createElement('td');
    cell.append(watch);
    row.append(cell);
    return row;
  }));
}

// The recording from half a minute before something happened; the ten minutes before that run through first, at once
async function watchMoment(gateway, atMs) {
  const response = await fetch('/api/replay', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({gateway, at_ms: atMs, speed: 1})});
  if (!response.ok) {
    toast((await response.json().catch(() => null))?.detail ?? 'That recording could not be played.');
    return;
  }
  stage.clear();
  timeline = [];
  location.hash = 'home';
  await selectSource(REPLAY_TAB);
  toast('Playing from half a minute before. The ten minutes before that run through first.');
}

// A CSV cell, quoted; one starting = + - @ (or a tab or return) is a formula to a spreadsheet, so it is kept as words
// (review C5-21, B-131).
function csvCell(value) {
  const text = String(value);
  return `"${(/^[=+\-@\t\r]/.test(text) ? `'${text}` : text).replaceAll('"', '""')}"`;
}

// The day here, as 2026-11-23: by UTC, an evening's download was named for the next day (review C5-21, B-131).
function localDay(when = new Date()) {
  return `${when.getFullYear()}-${String(when.getMonth() + 1).padStart(2, '0')}-${String(when.getDate()).padStart(2, '0')}`;
}

function downloadAlerts() {
  const cell = csvCell;
  const day = localDay();
  const lines = [['Began', 'What', 'Asked after', 'Alarm after', 'How it ended', 'Answered in'],
    ...alertRows.map((r) => [r.began, r.what, r.asked, r.alarm, r.ended, r.answered])].map((row) => row.map(cell).join(','));
  const link = Object.assign(document.createElement('a'), {href: URL.createObjectURL(new Blob(['\ufeff' + lines.join('\r\n')], {type: 'text/csv'})),
    download: `s2i-alerts-${day}.csv`});
  link.click();
  URL.revokeObjectURL(link.href);
}

async function runChecks() {
  const list = $('checks');
  list.hidden = false;
  list.replaceChildren(Object.assign(document.createElement('li'), {textContent: 'Checking...'}));
  let checks;
  try {
    const response = await fetch('/api/check');
    if (!response.ok) throw new Error('not read');
    checks = await response.json();
  } catch {
    // not "Checking..." for ever (review C5-13, B-082)
    list.replaceChildren(Object.assign(document.createElement('li'), {textContent: NOT_ANSWERING}));
    return;
  }
  list.replaceChildren(...checks.map((check) => {
    const item = document.createElement('li');
    item.dataset.good = check.good;
    item.append(icon(check.good ? 'check' : 'alert'), Object.assign(document.createElement('span'), {textContent: check.name}));
    if (check.fix) item.append(Object.assign(document.createElement('small'), {textContent: check.fix}));
    return item;
  }));
}

// What the Hub said last is no longer known, so no area may keep showing it (SRS-03). stalled: the connection is open
// but the Hub has stopped sending its state (B-014).
// A concern shown while it is not live is the last known, not what is going on now; it stays (it may still be real) and
// says so (review of fac9b7a)
function staleWords(g) {
  if (hubLostMs === null) return '';
  // going to look is for a live room only: a recording's or practice's alarm is no one's (review 18A)
  return g?.kind === 'gateway' ? ' This is the last the page heard before FallSentry Hub stopped updating it; '
    + 'if someone may need help, please still go and look.' : ' FallSentry Hub has stopped updating this page.';
}

function hubGone(stalled = false) {
  hubLostMs ??= performance.now();
  stateStale = true;
  gate.stalled();   // only the first call of a stall starts one: an answer asked for before it is of no use
  for (const g of hub?.gateways ?? []) {
    g.connected = false;
    g.alerts = [];
    for (const zone of g.zones) zone.state = 'unknown';
  }
  stage.clear();   // nor the figure keep moving as if it were live
  const banner = $('hub-lost');
  banner.hidden = false;
  const waited = performance.now() - hubLostMs < HUB_PATIENCE_MS;
  banner.textContent = stalled
    ? (waited ? 'FallSentry Hub has stopped sending the room’s state. What is shown may be out of date.'
      : 'FallSentry Hub has stopped sending the room’s state, so this page cannot show what is going on. Close FallSentry Hub and open it again.')
    : (waited ? 'Reconnecting to FallSentry Hub.' : 'FallSentry Hub has stopped. Close this window and open FallSentry Hub again.');
  render();
}

// Once a second: an open connection that brings no state is a Hub stuck or failing, not a quiet room (B-014)
setInterval(() => {
  if (closing.closing || liveSocket?.readyState !== WebSocket.OPEN || lastStateMs === null) return;
  if (performance.now() - lastStateMs >= STATE_STALE_MS) hubGone(true);
  // the recovery goes on with nothing coming at all: a silent connection never asked or started again (review 10)
  const said = gate.tick(performance.now());
  if (said.ask) askFresh();
  if (said.restart) restartLink();
}, 1000);

// Whether this state is live and may be shown (live-state.js), and what it asks: the Hub's state as it is now, or a new
// connection.
function liveState(message) {
  const said = gate.state(message.t_ms, performance.now());
  if (!said.live && !stateStale) hubGone(true);   // live until now, and this one far behind: say so at once
  if (said.ask) askFresh();
  if (said.restart) restartLink();
  return said.live;
}

// Started again on purpose: the banner says it is reconnecting, not that the Hub has stopped.
function restartLink() {
  if (liveSocket?.readyState !== WebSocket.OPEN) return;
  hubLostMs = performance.now();
  liveSocket.close();   // its close handler reconnects
}

// Asked of this stall only, and given up after FRESH_ASK_MS: one request that hung kept the page out of date for good,
// whatever the connection brought (review 8, B-014).
function askFresh() {
  if (askingFresh) return;
  askingFresh = true;
  const round = gate.round;
  const askedAt = performance.now();
  const giveUp = new AbortController();
  const timer = setTimeout(() => giveUp.abort(), FRESH_ASK_MS);
  fetch('/api/state', {cache: 'no-store', signal: giveUp.signal}).then((answer) => answer.json())
    .then((state) => {
      if (typeof state?.t_ms !== 'number') throw new Error('no state');
      gate.answered(state.t_ms, askedAt, round);   // a late one, of another stall or connection, is not taken
    })
    .catch(() => {
      if (gate.gaveUp(round).restart) restartLink();
    })
    .finally(() => {
      clearTimeout(timer);
      askingFresh = false;
    });
}

let savedShape = null;   // the room as last saved, for words about its walls
let savedRadar = null;   // and its radar, as last read
let shapeKnown = false;  // whether any read of the room has come
let shapeShown = 0;      // the number of the read the room confirmed comes from
let savedPrevious = null; // and whether a room drawn is set aside, when known

// onlyKnown: on the Room page the stage shows the draft, so only what is saved is learnt, for the words about its walls
// (sixth review, 11/21: after a save there, strip results were worded with the old wall lengths)
async function loadShape(onlyKnown = false) {
  const asked = ++shapeReads;
  let answer;
  try {
    const response = await fetch(`${ROOM_API}/shape`);
    if (!response.ok) throw new Error('not read');
    answer = await response.json();
  } catch {
    return;   // the room as drawn stays as it was until it can be read (sixth review, 11/21)
  }
  // read again since, here or by the Room page: that read is the newer, and this answer, come after it, put the old
  // room back (review P2B, B-132)
  const {shape, radar} = answer;
  if (!roomConfirmed(shape, radar, asked, answer.previous)) return;
  if (onlyKnown) return;
  if (shape) stage.setShape(shape);
  else if (stage.outline !== stage.sampleOutline) stage.setShape(null);
  // The height entered in Settings, drawn room or not: the points and hands are drawn up from it
  if (radar && stage.radar.height !== radar.height) stage.setRadar({...stage.radar, height: radar.height});
}

// The room as saved, read here or by the Room page: taken if no read asked for later has been (review P2F).
function roomConfirmed(shape, radar, asked, previous) {
  if (asked == null || asked <= shapeShown) return false;
  shapeShown = asked;
  savedShape = shape;
  if (radar !== undefined) savedRadar = radar;   // back to the sample room, the height entered stays
  if (previous !== undefined) savedPrevious = Boolean(previous);
  shapeKnown = true;
  return true;
}

// The room as the Room page has it, read there or saved there, confirmed. Off that page (a save answered after it was
// left) Home shows it at once; refused, it changes nothing (review P2K, B-132: a save answered late put its
// room over a newer one Home showed).
function roomPageConfirmed(shape, radar, asked, previous) {
  const taken = roomConfirmed(shape, radar, asked, previous);
  if (taken && page !== 'room') showConfirmedRoom();
  return taken;
}

// The room last confirmed, for the Room page to take when a read of the app's own, asked after the page's, was
// answered first (review P2I: Room opened first thing, its editor was left empty)
function confirmedRoom() {
  return shapeKnown ? {shape: savedShape, radar: savedRadar, previous: savedPrevious ?? undefined} : null;
}

// Leaving Room: the stage shows the room as last confirmed saved, if one has been; the draft stays in its editor.
// By the Room page's own, the room of an earlier visit went over a newer one Home had read (review P2F,
// B-132), and with none read yet the sample room stood in (review P2E).
function showConfirmedRoom() {
  if (!shapeKnown) return;
  stage.setShape(savedShape);
  if (savedRadar && stage.radar.height !== savedRadar.height) stage.setRadar({...stage.radar, height: savedRadar.height});
}

// The room saved again (elsewhere, or while away): read, and on the Room page its editor takes it unless it holds a
// draft, which stays over the room now saved (review P2A, B-132: it went on showing the old room).
function roomChanged() {
  loadShape(page === 'room');
  // registered like an opening: not read, it is tried again (review P2C, B-082)
  if (page === 'room') remember(roomPage.open());
}

function connect() {
  const socket = new WebSocket(`ws://${location.host}/ws/live`);
  liveSocket = socket;
  socket.addEventListener('open', () => {
    // connected is not yet live: the banner and the stillness stay until this connection's first state (review
    // of fac9b7a: open hid the warning and let frames through before any state came)
    lastStateMs = performance.now();   // its first state is due within a second
    stateStale = true;
    gate.opened(performance.now());
  });
  socket.addEventListener('close', () => {
    if (closing.closing) {
      closing.gone();   // closed on purpose: no "Reconnecting", and nothing to reconnect to
      return;
    }
    hubGone();
    setTimeout(connect, 1000);
  });
  socket.addEventListener('message', (event) => {
    const message = JSON.parse(event.data);
    if (message.type === 'state') {
      // only a live state says the Hub is keeping up: one that comes far behind is no sign of life (review 9)
      if (!liveState(message)) return;
      lastStateMs = performance.now();
      if (stateStale) {
        stateStale = false;
        hubLostMs = null;
        $('hub-lost').hidden = true;
        if (selected) loadTimeline();   // what came while it was stuck or away
        if (selected && page === 'history') loadEvents();
        roomChanged();                  // and the room, drawn again elsewhere meanwhile (review C5-22, B-132)
      }
      hub = message;
      // the Hub serves another build of this page now (it was updated): told, and the page is loaded again when it is
      // next changed, not under what is being done here (review C5-22, B-132)
      if (message.web && webBuild && message.web !== webBuild && !pageUpdated) {
        pageUpdated = true;
        toast('FallSentry Hub was updated. The page will load the new version when you next change pages.', 10_000);
      }
      webBuild ??= message.web;
      layoutHeard(message.room?.version);
      replayVersionHeard(message.replay?.version);
      // the page shown, if its reads were not answered, opened again while the Hub answers, at most every
      // RETRY_OPEN_MS: tried only when the Hub came back, one failing after that was never tried again (review
      // P2B, B-082)
      if (failedPage && failedPage === page && performance.now() >= retryOpenAt) {
        retryOpenAt = performance.now() + RETRY_OPEN_MS;
        failedPage = null;
        setPage(page);
      }
      chooseDefault();
      render();
    } else if (message.type === 'replay_reset') {
      replayVersionHeard(message.version, true);
    } else if (message.type === 'voice') {
      voicePage.heard(message);
    } else if (message.type === 'shape') {
      roomChanged();
    } else if (message.type === 'layout') {
      // the areas saved again (elsewhere, or by the walls traced): not heard, the Areas editor and its older layouts
      // stayed as they were, and a save there put the old ones back (review C5-11, B-080)
      layoutHeard(message.version);
    } else if (message.type === 'frame' && message.gateway === selected && !stateStale) {
      // frames without the state beside them: the figure would move as if all were well (B-014)
      stage.setFrame(message);
      renderListening(message.bursts ?? 0);
      framesThisSecond += 1;
      framesToRun += 1;
      if (page === 'devices' && framesToRun >= RUN_EVERY_FRAMES) {
        framesToRun = 0;
        beads.run();
      }
    } else if (message.type === 'points' && message.gateway === selected && !stateStale) {
      stage.setPoints(message);
    } else if (message.type === 'timeline' && message.entry.gateway === selected) {
      mergeRecent([message.entry]);
      renderRecent();
      announce(message.entry);
      if (shownInEvents(message.entry) && !events.some((e) => e.id === message.entry.id)) addEvent(message.entry);
      if (HISTORY_EVENTS.has(message.entry.kind)) loadHistory();
      if (page === 'devices' && ['drill.fall', 'drill.full'].includes(message.entry.kind)) loadFalls();
    }
  });
}

stage.onSelect = (kind, id) => {
  if (kind === 'device') {
    device = id;
    location.hash = 'devices';
  } else {
    openArea(id);
  }
};

for (const button of $('views').children) {
  button.addEventListener('click', () => {
    view = button.dataset.view;
    $('stage').dataset.view = view;
    stage.setView(view);
    for (const other of $('views').children) other.setAttribute('aria-pressed', String(other === button));
  });
}

$('back-live').addEventListener('click', backToLive);
// Settings changed from the banner: the page showing them reads them again (sixth review, 11/21: still showed "off")
document.addEventListener('s2i-toast', (event) => toast(event.detail));
document.addEventListener('s2i-settings', () => {
  if (page === 'settings') settingsPage.open();
  if (page === 'lights') lightsPage.open();
  if (page === 'voice') {
    voicePage.close();
    voicePage.open();
  }
});
$('replay-pause').addEventListener('click', () => fetch('/api/replay/pause', {method: 'POST', headers: {'Content-Type': 'application/json'},
  body: JSON.stringify({paused: !hub?.replay?.paused})}));
$('replay-seek').addEventListener('input', () => {
  seeking = true;
  renderReplayControls();
});
$('replay-seek').addEventListener('change', seekReplay);
$('guest-dnd').addEventListener('click', () => toggleGuest('do_not_disturb'));
$('guest-mur').addEventListener('click', () => toggleGuest('make_up_room'));
$('guest-service').addEventListener('click', () => toggleGuest('in_service'));
$('guest-rented').addEventListener('click', () => toggleGuest('rented'));
$('update-start').addEventListener('click', startUpdate);
$('care-ok').addEventListener('click', () => acknowledge(selected));
$('care-bar-ok').addEventListener('click', () => acknowledge($('care-bar').dataset.gateway));
$('recordings-due-delete').addEventListener('click', () => answerRecordingsDue('delete'));
$('recordings-due-keep').addEventListener('click', () => answerRecordingsDue('keep'));
try {
  $('care-by').value = localStorage.getItem('s2i.checkedBy') ?? '';
} catch {
  // nothing remembered
}
$('care-bar-show').addEventListener('click', () => {
  selectSource($('care-bar').dataset.gateway);
  location.hash = 'home';
});
$('tab-events').addEventListener('click', () => showHistoryTab('events'));
$('tab-alerts').addEventListener('click', () => showHistoryTab('alerts'));
$('morning-more').addEventListener('click', () => setTimeout(() => showHistoryTab('alerts'), 0));
$('alerts-days').addEventListener('change', loadAlerts);
$('alerts-csv').addEventListener('click', downloadAlerts);
$('tab-recordings').addEventListener('click', () => showHistoryTab('recordings'));
$('tab-activity').addEventListener('click', () => showHistoryTab('activity'));
$('check-run').addEventListener('click', runChecks);
$('drill-walk').addEventListener('click', () => startDrill('walk'));
$('drill-wave').addEventListener('click', () => startDrill('wave'));
$('drill-posture').addEventListener('click', () => startDrill('posture'));
$('drill-seat').addEventListener('click', () => startDrill('seat'));
$('drill-fall').addEventListener('click', () => startDrill('fall'));
$('drill-full').addEventListener('click', () => startDrill('full'));
$('drill-trace').addEventListener('click', () => startDrill('trace'));
$('drill-places').addEventListener('click', () => startDrill('places'));
$('drill-strip').addEventListener('click', () => startDrill('strip'));
$('room-trace').addEventListener('click', () => startDrill('trace'));
$('zone-places').addEventListener('click', () => startDrill('places'));
$('event-filter').addEventListener('change', () => loadEvents());
$('events-earlier').addEventListener('click', () => loadEvents(true));
$('events-latest').addEventListener('click', () => loadEvents(false));
$('zone-add').addEventListener('click', () => editor.add());
$('zone-remove').addEventListener('click', () => editor.remove());
$('zone-discard').addEventListener('click', () => {
  editor.discard();
  // the layout it began from was saved over: the one saved now is read, not the old one put back (review C5-11, B-080)
  if (latestLayout != null && draftFrom != null && latestLayout !== draftFrom) remember(openEditor());
});
$('zone-versions').addEventListener('change', renderRestore);
$('zone-tools').addEventListener('focusout', renderZoneForm);
$('zone-name').addEventListener('input', (event) => editor.update({name: event.target.value}));
$('zone-kind').addEventListener('change', (event) => editor.update({kind: event.target.value}));
for (const key of ['x0', 'x1', 'y0', 'y1']) {
  $(`zone-${key}`).addEventListener('input', (event) => {
    if (event.target.value !== '') editor.update({[key]: Number(event.target.value)});
  });
}

async function saveZones(request, note) {
  try {
    const response = await request;
    if (response.ok) {
      const layout = await response.json();
      editor.load(layout.zones, editor.selectedId);
      draftFrom = latestLayout = layout.version;
      await loadLayouts(note(layout));
      return;
    }
    const body = await response.json().catch(() => null);
    const detail = body?.detail;
    $('zone-status').textContent = Array.isArray(detail) ? detail[0].msg.replace(/^Value error, /, '') : detail ?? 'That layout could not be saved.';
  } catch {
    $('zone-status').textContent = 'FallSentry Hub is not responding. Try again in a moment.';
  }
}

function draftProblem() {
  if (editor.zones.some((zone) => !zone.name.trim())) return 'Every area needs a name.';
  return editor.zones.length > MAX_AREAS ? `A room can have up to ${MAX_AREAS} areas.` : null;
}

// The areas drafted, saved: asked first if the layout was saved over since the draft began, elsewhere or by the walls
// traced; saved without asking, the draft put back what was changed there (review C5-11, B-080).
async function submitZones() {
  const problem = draftProblem();
  if (problem) {
    $('zone-status').textContent = problem;
    return;
  }
  let asks = 0;   // the first question counted with the rest, SAVE_ASKS in all (review P2G: four were put)
  const replace = () => {
    asks += 1;
    return ask({title: 'Replace the areas saved elsewhere?', ok: 'Save mine', keep: 'Keep theirs',
      body: 'The areas were saved again somewhere else since you began these changes. Saving yours replaces them.'});
  };
  const clash = () => {
    zoneNote = CHANGED_ELSEWHERE;
    renderZoneForm();
  };
  // nothing saved to go by yet (its first read not come, or failed): not saved, sent with no version, a draft of one
  // area put over the saved ones unasked (review P2G, B-080)
  if (draftFrom == null) {
    zoneNote = STILL_READING;
    renderZoneForm();
    remember(openEditor());
    return;
  }
  // Saved over a version only as asked: the one the Hub had when the question was put. Sent over none, a layout saved
  // while the question was open was saved over too, asked about once (review P2F, B-080).
  let base = draftFrom;
  if (latestLayout != null && draftFrom != null && latestLayout !== draftFrom) {
    const asked = latestLayout;
    if (!(await replace())) return;
    base = asked;
  }
  const send = (over) => fetch(`${ROOM_API}/layout`, {method: 'PUT', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(over == null ? {zones: editor.zones} : {zones: editor.zones, base_version: over})});
  // and the Hub checks last, by that version: unheard of here (the page away when it was saved), a newer layout was
  // saved over unasked (review P2E, B-080); refused, it says the version now, and that is asked about
  for (;;) {
    const answer = await send(base).catch(() => null);
    if (answer?.status !== 409) {
      await saveZones(answer ? Promise.resolve(answer) : Promise.reject(new Error('not answered')), () => 'All changes saved.');
      return;
    }
    const now = (await answer.json().catch(() => null))?.detail?.version;
    if (!Number.isInteger(now)) return clash();
    latestLayout = now;
    // saved again elsewhere at every turn: left to be tried again, not asked once more for nothing
    if (asks >= SAVE_ASKS || !(await replace())) return clash();
    base = now;
  }
}

// The version of the saved layout the Hub states, in every state, or says it saved again: heard, a draft begun from an
// older one says so, and with none the Areas page reads the newer (review P2E, B-080: away when it was saved,
// the page went by its own and a draft was saved over it).
function layoutHeard(version) {
  if (!Number.isInteger(version) || version === latestLayout) return;
  const known = latestLayout != null;
  latestLayout = version;
  if (known && page === 'areas') remember(openEditor());
}

$('zone-tools').addEventListener('submit', (event) => {
  event.preventDefault();
  submitZones();
});
$('zone-restore').addEventListener('click', () => {
  saveZones(fetch(`${ROOM_API}/restore`, {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({version: Number($('zone-versions').value)})}), (layout) => `Back to the layout from ${moment(layout.saved_ms)}.`);
});
$('zone-template').addEventListener('click', () => saveZones(fetch(`${ROOM_API}/template`, {method: 'POST'}), () => 'Back to the sample room.'));

addEventListener('hashchange', () => {
  if (pageUpdated) location.reload();   // the Hub was updated: its page, on the page asked for
  else setPage(location.hash.slice(1));
});
addEventListener('beforeunload', (event) => {
  if (editor.dirty || roomPage.editor.shape && roomPage.editor.dirty) event.preventDefault();
});

setInterval(() => {
  rate.push(selected ? framesThisSecond : null);
  rate.shift();
  framesThisSecond = 0;
  if (page === 'devices') renderRate();
}, 1000);

setInterval(() => {
  const g = current();
  renderSourceLabel();
  renderSay(g);
  if (g && !g.connected) renderUpdate(g);
}, 250);

buildRate();
renderLater();
loadShape();   // before the page opens: opened at Room, its read is the later, and the one taken (review P2I)
setPage(location.hash.slice(1));
connect();

window.hubForTests = {stage, roomPage, editor};
