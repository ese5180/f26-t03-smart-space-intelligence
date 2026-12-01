// Every board S²I uses, each with a name of its own, and only the certified ones used (the user, 11/21: "雷达节点，只能用
// 我们认证的xiao链接的雷达。灯带节点，只能用我们认证的Xiao。如果之后加更多的灯带也方便区分"). The Hub knows each board by its
// chip and names a new one by itself; nothing a XIAO sends is used until someone here certifies it (boards.py).
import {ask} from './guard.js';

const $ = (id) => document.getElementById(id);
const KIND = {gateway: 'Gateway', radar: 'Radar node', light: 'Light node', speaker: 'Speaker node'};

function shortKey(key) {
  return key.length > 17 ? `${key.slice(0, 8)}…${key.slice(-6)}` : key;
}

function button(text, onClick, primary = false) {
  const made = Object.assign(document.createElement('button'), {type: 'button', className: `button${primary ? ' primary' : ' quiet'}`, textContent: text});
  made.addEventListener('click', onClick);
  return made;
}

export class BoardsCard {
  constructor(moment) {
    this.moment = moment;   // (t_ms) -> words for when
    this.signature = '';
    this.busy = false;
  }

  // boards: the Hub's list; here: the ids of the boards connected now
  show(boards, here) {
    const list = $('board-list');
    if (!boards || this.busy || list.contains(document.activeElement) && document.activeElement.tagName === 'INPUT') return;
    // what the list shows but the time each was last seen: the gateway's IDENTITY every 10 s changed that, and the list
    // was made again, the focus and a click lost (review C5-19, B-129); the time is put in place
    const signature = JSON.stringify([boards.map(({last_ms, ...rest}) => rest), [...here].sort()]);
    if (signature === this.signature) {
      this.when(boards, here);
      return;
    }
    this.signature = signature;
    $('boards-empty').hidden = boards.length > 0;
    list.replaceChildren(...boards.map((board) => this.item(board, here.has(board.id))));
  }

  when(boards, here) {
    for (const board of boards) {
      const line = $('board-list').querySelector(`li[data-board="${CSS.escape(board.id)}"] .board-when`);
      if (line) line.textContent = this.whenWords(board, here.has(board.id));
    }
  }

  whenWords(board, now) {
    return now ? 'Connected now' : `Last seen ${this.moment(board.last_ms)}`;
  }

  item(board, now) {
    const node = board.kind !== 'gateway';
    const item = Object.assign(document.createElement('li'), {className: 'board'});
    item.dataset.board = board.id;
    item.dataset.now = String(now);
    item.dataset.waiting = String(node && !board.certified);
    const name = Object.assign(document.createElement('input'), {type: 'text', value: board.name, maxLength: 40,
      className: 'board-name', spellcheck: false});
    name.setAttribute('aria-label', `Name of ${board.name}`);
    name.addEventListener('keydown', (event) => {
      if (event.key === 'Enter') name.blur();
      if (event.key === 'Escape') {
        name.value = board.name;
        name.blur();
      }
    });
    name.addEventListener('change', () => this.rename(board, name));
    const status = !node ? KIND.gateway : board.certified ? `${KIND[board.kind]}, certified for ${board.owner_name ?? 'a gateway'}`
      : `${KIND[board.kind]}, not certified: nothing it sends is used`;
    const words = Object.assign(document.createElement('p'), {className: 'board-words'});
    words.append(Object.assign(document.createElement('span'), {className: 'board-status', textContent: status}),
      Object.assign(document.createElement('span'), {className: 'board-when', textContent: this.whenWords(board, now)}),
      Object.assign(document.createElement('code'), {textContent: shortKey(board.key), title: board.key}));
    const actions = Object.assign(document.createElement('div'), {className: 'board-actions'});
    if (node && !board.certified) actions.append(button('Certify', () => this.certify(board), true));
    if (node && board.certified) actions.append(button('Take away', () => this.uncertify(board)));
    if (!node) {
      for (const kind of ['radar', 'light', 'speaker']) {
        const looking = board.looking?.includes(kind);
        const add = button(looking ? `Looking for a ${KIND[kind].toLowerCase()}…` : `Add a ${KIND[kind].toLowerCase()}`, () => this.look(board, kind));
        add.disabled = looking || !now;
        if (!now) add.title = `${board.name} is not connected`;
        actions.append(add);
      }
    }
    actions.append(button('Forget', () => this.forget(board)));
    item.append(name, words, actions);
    return item;
  }

  async rename(board, input) {
    const wanted = input.value.trim();
    if (!wanted || wanted === board.name) {
      input.value = board.name;
      return;
    }
    const reply = await this.send(`/api/boards/${encodeURIComponent(board.id)}`, {method: 'PUT',
      headers: {'Content-Type': 'application/json'}, body: JSON.stringify({name: wanted})});
    if (!reply) input.value = board.name;
    else this.note(`${board.name} is now called ${wanted}.`);
  }

  async certify(board) {
    const sure = await ask({title: `Certify ${board.name}?`, ok: 'Certify', keep: 'Not now',
      body: `Only certify a board that is yours. ${board.name} (${board.key}) is then used by the gateway that has it, and that gateway takes no other ${KIND[board.kind].toLowerCase()} unless you add one.`});
    if (sure && await this.send(`/api/boards/${encodeURIComponent(board.id)}/certify`, {method: 'POST'})) {
      this.note(`${board.name} is certified.`);
    }
  }

  async uncertify(board) {
    const sure = await ask({title: `Take ${board.name}'s certificate away?`, ok: 'Take it away', keep: 'Keep it certified',
      body: `Nothing ${board.name} sends is used after this${board.kind === 'radar' ? ': the room is not watched until a radar node is certified again' : ''}.`});
    if (sure && await this.send(`/api/boards/${encodeURIComponent(board.id)}/uncertify`, {method: 'POST'})) {
      this.note(`${board.name} is no longer certified.`);
    }
  }

  async look(board, kind) {
    const what = KIND[kind].toLowerCase();
    const sure = await ask({title: `Add a ${what} to ${board.name}?`, ok: 'Look for one', keep: 'Not now',
      body: `For two minutes ${board.name} lets go of its own ${what} and connects to another one it can hear, one that no other gateway has. Then certify the new one here. ${kind === 'radar' ? 'The room is not watched while it looks.' : ''}`});
    if (sure && await this.send(`/api/boards/${encodeURIComponent(board.id)}/look`, {method: 'POST',
      headers: {'Content-Type': 'application/json'}, body: JSON.stringify({kind})})) {
      this.note(`${board.name} is looking for a ${what}. Power the new one on near it.`);
    }
  }

  async forget(board) {
    const node = board.kind !== 'gateway';
    const sure = await ask({title: `Forget ${board.name}?`, ok: 'Forget it', keep: 'Keep it',
      body: node ? `Its certificate goes with it. If ${board.name} is seen again it is named again, and waits to be certified.`
        : `The certificates of its nodes go with it. If ${board.name} is seen again it is named again, as a new board.`});
    if (sure && await this.send(`/api/boards/${encodeURIComponent(board.id)}`, {method: 'DELETE'})) {
      this.note(`${board.name} is forgotten.`);
    }
  }

  note(words) {
    $('boards-note').textContent = words;
  }

  // The reply's list; null and a note when it did not work
  async send(url, options) {
    this.busy = true;
    try {
      const reply = await fetch(url, options);
      const body = await reply.json().catch(() => null);
      if (!reply.ok) {
        this.note((Array.isArray(body?.detail) ? body.detail[0]?.msg : body?.detail) ?? 'That did not work. Try again.');
        return null;
      }
      this.signature = '';
      return body;
    } catch {
      this.note('FallSentry Hub is not responding. Try again in a moment.');
      return null;
    } finally {
      this.busy = false;
    }
  }
}
