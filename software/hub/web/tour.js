// A guided run through what the room can do, for a booth or a first look. Practice only, so nothing is real.
const pause = (ms) => new Promise((done) => { setTimeout(done, ms); });

const STEPS = [
  {say: 'Radar sees where someone is. There is no camera in this room.', wait: 5000},
  {say: 'Standing by the window and waving works the curtains.', act: 'wave', wait: 15000},
  {say: 'If someone stops suddenly and stays down, FallSentry asks first...', act: 'fall', wait: 13000},
  {say: '...and if nobody answers, it tells staff.', wait: 10000},
  {say: 'Getting up ends the concern.', act: 'get_up', wait: 8000},
  {say: 'When someone goes out, the room waits to be sure before it looks empty.', act: 'go_out', wait: 34000},
  {say: 'Housekeeping sees which room to try first. They still knock.', wait: 7000},
  {say: 'When someone comes back, the room says so at once.', act: 'get_up', wait: 8000},
  {say: 'That is the tour. Everything here is practice data.', wait: 4000},
];

let playing = false;

export async function playTour(act, say) {
  if (playing) return;
  playing = true;
  for (const step of STEPS) {
    say(step.say, step.wait);
    if (step.act) act(step.act)();
    await pause(step.wait);
  }
  playing = false;
}
