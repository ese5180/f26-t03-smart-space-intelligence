// Close S²I Hub from inside the Hub, in Settings, This computer: it asks first, then the Hub closes what the desktop's
// Close S2I Hub closes: the speaker and the assistant, the light strip, the language model, the Hub and, on Windows,
// this window (stop.ps1 closes it and says what it closed in a small box). Stopping the radar, the strip and the
// assistant for a while is the rail's On switch (power.js), which keeps the Hub.
const $ = (id) => document.getElementById(id);
const GIVE_UP_MS = 45_000;   // stop.ps1 waits 20 s for the Hub and then stops it outright: it is over well before this
const AGAIN = 'To open FallSentry again, use its icon on the desktop.';
const LOOK_AGAIN_MS = 3000;   // once closed, how often the page looks whether the Hub is there again
const LOOK_FOR_MS = 2500;     // and how long one look may take, its answer read to the end included

function lines(done) {
  const said = [];
  if (done.lights_off?.length) said.push('The light strip is dark.');
  if (done.lights_not_answering?.length) said.push('The light strip did not answer: it may still be lit.');
  if (done.model_released) said.push('The language model has left the graphics card.');
  said.push('The speaker and the voice assistant have stopped.');
  return said;
}

export class Closing {
  constructor(needsHelp, reconnect = () => {}) {
    this.needsHelp = needsHelp;   // () => whether someone may need help now, which closing would end
    this.reconnect = reconnect;   // () => the page connects to the Hub again, if it is not connected
    this.closing = false;
    this.closed = false;
    this.timer = null;
    this.looking = null;
    this.round = 0;   // counts the rounds of looking: an answer to an earlier one says nothing now
    $('close-open').addEventListener('click', () => this.ask());
    $('close-dialog').addEventListener('close', () => {
      if ($('close-dialog').returnValue === 'close') this.close();
    });
    $('closed-back').addEventListener('click', () => this.back());
  }

  ask() {
    $('close-warn').hidden = !this.needsHelp();
    $('close-dialog').returnValue = '';
    $('close-dialog').showModal();
  }

  async close() {
    this.closing = true;
    this.show('Closing FallSentry Hub', [], 'Stopping the speaker, darkening the light strip and unloading the language model.');
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.stuck(), GIVE_UP_MS);
    let reply;
    try {
      reply = await fetch('/api/close', {method: 'POST'});
    } catch {
      return;   // the Hub stopped before it answered: its socket closing says it is closed
    }
    if (!reply.ok) {
      this.stuck((await reply.json().catch(() => ({}))).detail);
      return;
    }
    const done = await reply.json().catch(() => ({}));
    if (done.by === 'hub') this.finished(lines(done));
  }

  // The Hub's socket closed while closing: it has stopped. Or it was started again (supervise, the desktop): the page
  // keeps looking, and says so if it is, rather than stand still showing it closed (review of 11/23, B-076)
  gone() {
    if (!this.closed) this.finished([]);
    clearInterval(this.looking);
    const round = ++this.round;
    let asking = false;   // one look at a time: two in the air, the slower one came back after Back (review 19B)
    this.looking = setInterval(async () => {
      if (asking) return;
      asking = true;
      // given up after LOOK_FOR_MS: an answer whose body never ended held every look after it (review 23C)
      const stop = new AbortController();
      const late = setTimeout(() => stop.abort(), LOOK_FOR_MS);
      try {
        // the Hub, by its own answer: any page that answers 200 on the port was taken for it (review 22C)
        const answer = await fetch('/api/windows', {cache: 'no-store', signal: stop.signal});
        const said = answer.ok ? await answer.json().catch(() => null) : null;
        const there = said !== null && typeof said === 'object' && 'open' in said;
        if (there && round === this.round) this.cameBack();
      } catch { /* still closed */ } finally {
        clearTimeout(late);
        asking = false;
      }
    }, LOOK_AGAIN_MS);
  }

  stopLooking() {
    this.round++;
    clearInterval(this.looking);
    this.looking = null;
  }

  cameBack() {
    this.stopLooking();
    this.closed = false;
    this.closing = false;
    this.show('FallSentry Hub is running again', [], 'It was started again after it closed. Go back to see the room.', true);
  }

  finished(said) {
    this.closed = true;
    clearTimeout(this.timer);
    this.show('FallSentry Hub is closed', said, `You can close this window. ${AGAIN}`);
  }

  stuck(why) {
    if (this.closed) return;
    this.closing = false;
    this.show('FallSentry Hub is still running', [], `${why ?? 'It did not close.'} Try again, or use its Close icon on the desktop.`, true);
  }

  // Back to the page, connected again if the connection went: hidden over a closed connection, the page stood still with
  // no word of it (B-076)
  back() {
    this.stopLooking();   // a look still in the air when Back was pressed opened this again
    $('closed-screen').hidden = true;
    this.reconnect();
  }

  show(title, said, note, canGoBack = false) {
    $('closed-screen').hidden = false;
    $('closed-screen').dataset.done = String(this.closed);
    $('closed-title').textContent = title;
    $('closed-list').replaceChildren(...said.map((words) => Object.assign(document.createElement('li'), {textContent: words})));
    $('closed-note').textContent = note;
    $('closed-back').hidden = !canGoBack;
  }
}
