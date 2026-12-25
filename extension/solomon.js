// What Solomon's extension does in any browser. The Solomon app on this Mac hands out
// commands; this does each in the tab the user has in front, or in the one the app names,
// and answers. Several tabs may be worked at once. No model is here. How a click, a key, a file or a picture reaches the
// page is the browser's own (`hands`: chrome-hands.js, firefox/hands.js).
import { api, inPage, sleep } from './api.js';
import {
  aimInPage,
  boxesInPage,
  bytesInPage,
  cursorInPage,
  listInPage,
  observeInPage,
  pictureInPage,
  scrollInPage,
} from './page.js';

// The manifest names no port: the app's own address, where the Solomon window is served.
const SERVER = 'http://127.0.0.1:8000/v1/solomon/browser';
const MOST_ITEMS = 150;
const RETRY_MS = 3_000;
// How long a page is watched for what an action changed, and how long it is left to finish.
const WATCH_MS = 2_000;
const LOOK_EVERY_MS = 150;
const SETTLE_MS = 350;

const NOT_A_PAGE =
  "The tab in front is one of the browser's own pages, which can't be read or clicked. Open a website in it.";

const SCROLL_KEYS = {
  pagedown: 'down',
  down: 'down',
  arrowdown: 'down',
  space: 'down',
  pageup: 'up',
  up: 'up',
  arrowup: 'up',
};

let hands = null;

const TAKEN = 'Another session is working in that tab. Open a tab of your own with `solomon open` and the address.';

/** The tab the user has in front, in a browser window of their own; not one another session has `taken`. */
async function frontTab(taken = []) {
  const { id: windowId } = await api.windows.getLastFocused({ windowTypes: ['normal'] });
  const [tab] = await api.tabs.query({ active: true, windowId });
  if (!tab || !/^(https?|file):/.test(tab.url ?? '')) throw new Error(NOT_A_PAGE);
  if (taken.includes(tab.id)) throw new Error(TAKEN);
  return tab;
}

const NOT_THERE = 'That tab is closed, or no longer on a web page. Look at it again by its address.';

/** The tab a command is for: the one it names by its id, wherever that is, or the one in front. */
async function tabOf({ tab: id, taken }) {
  if (!id) return frontTab(taken);
  const tab = await api.tabs.get(id).catch(() => null);
  if (!tab || !/^https?:/.test(tab.url ?? '')) throw new Error(NOT_THERE);
  return tab;
}

const bare = (address) => address.replace(/^https?:\/\/(www\.)?/, '');

/** The one open tab whose address starts with `address`, of those no other session has `taken`. */
async function tabAt(address, taken = []) {
  const there = (await api.tabs.query({})).filter(
    (tab) => /^https?:/.test(tab.url ?? '') && bare(tab.url).startsWith(bare(address)),
  );
  if (!there.length) throw new Error(`No open tab is at ${address}.`);
  const open = there.filter((tab) => !taken.includes(tab.id));
  if (!open.length) throw new Error(TAKEN);
  if (open.length > 1) throw new Error(`${open.length} open tabs are at ${address}. Give more of the address.`);
  return open[0];
}

const boxWords = ({ type, message }) => `a ${type} box says “${String(message).slice(0, 200)}”`;

/** Stops a command that a box open on the page would leave waiting. */
function free(tab) {
  const open = hands.box(tab.id);
  if (open) throw new Error(`Not done: ${boxWords(open)}. Answer it first: solomon answer ok, or cancel.`);
  return tab;
}

/** The page and the tab a command is for, as one thing to compare. A page that is loading has nothing to say yet. */
async function observe(input) {
  const tab = await tabOf(input).catch(() => null);
  // A box that opens meanwhile leaves the page unable to answer.
  const page = tab && (await Promise.race([inPage(tab.id, observeInPage).catch(() => null), hands.opened(tab.id)]));
  return { tab: tab?.id, title: tab?.title ?? '', ...page };
}

function differences(before, after) {
  const found = [];
  if (after.tab !== before.tab) found.push(`a new tab came to the front: “${after.title.slice(0, 60)}”`);
  else if (after.address !== before.address) found.push(`the page is now “${after.title.slice(0, 60)}”`);
  else if (after.title !== before.title) found.push(`the tab is now called “${after.title.slice(0, 60)}”`);
  const dialogs = (after.dialogs ?? []).filter((name) => !(before.dialogs ?? []).includes(name));
  if ((after.dialogs ?? []).length > (before.dialogs ?? []).length) found.push(`a dialog “${dialogs[0] ?? ''}” opened`);
  if ((after.dialogs ?? []).length < (before.dialogs ?? []).length) found.push('a dialog closed');
  if ((after.menus ?? 0) > (before.menus ?? 0)) found.push('a menu or list opened');
  if ((after.menus ?? 0) < (before.menus ?? 0)) found.push('a menu or list closed');
  if (after.checked !== before.checked && after.checked !== null) {
    found.push(`it is now ${after.checked === true || after.checked === 'true' ? 'on' : 'off'}`);
  }
  if (after.open !== before.open && after.open !== null) found.push(after.open === 'true' ? 'it opened' : 'it closed');
  if (after.focus && after.focus !== before.focus && !after.onAimed) found.push(`focus is now on ${after.focus}`);
  if (after.address === before.address && after.scrolled !== before.scrolled) {
    found.push(
      `the page scrolled ${after.scrolled > before.scrolled ? 'down' : 'up'}: list it again to see what is there now`,
    );
  }
  if (after.field !== before.field && after.focus === before.focus) found.push("the field's text changed");
  if (!found.length && (after.words !== before.words || after.controls !== before.controls)) {
    found.push('what the page shows changed');
  }
  return found;
}

/** What became different since `before`: watched until something does, or a tab is `made`, then left to finish. */
async function whatChanged(before, input, made = []) {
  const end = Date.now() + WATCH_MS;
  for (;;) {
    const open = before.tab && hands.box(before.tab);
    if (open) return [boxWords(open)];
    let found = differences(before, await observe(input));
    if (found.length) {
      await sleep(SETTLE_MS);
      found = differences(before, await observe(input));
      if (found.length) return found;
    }
    if (made.length || Date.now() > end) return [];
    await sleep(LOOK_EVERY_MS);
  }
}

/** Brings item `number` into view and says where it is, or throws why it can't be pressed. */
async function aimAt(tab, number) {
  const aim = await inPage(tab.id, aimInPage, [number]);
  if (aim.error) throw new Error(aim.error);
  return aim;
}

// With its port: two apps on this Mac are two sites.
const siteOf = (address) => new URL(address).host.replace(/^www\./, '');

/** Waits, a few seconds at most, until a tab has loaded. */
async function loaded(tabId) {
  for (let tries = 0; tries < 40; tries += 1) {
    await sleep(200);
    const tab = await api.tabs.get(tabId);
    if (tab.status === 'complete') return tab;
  }
  return api.tabs.get(tabId);
}

async function bringForward(tab) {
  await api.tabs.update(tab.id, { active: true });
  await api.windows.update(tab.windowId, { focused: true });
}

/**
 * Watches for the tabs a page opens itself while a session works in it, out of the user's sight.
 * They are the session's too (`made`), and what the user has in front stays in front.
 */
async function watchOpened(tab) {
  const [front] = await api.tabs.query({ active: true, windowId: tab.windowId });
  const created = [];
  const made = [];
  let asked = 0;
  // Chrome calls the tab in front the opener, even of what a page behind it opened: only the page's
  // own word (`hands.whenOpening`) says whose it is. The two may come in either order.
  const match = () => {
    while (asked && created.length) {
      asked -= 1;
      const opened = created.shift();
      made.push(opened.id);
      if (front && front.id !== tab.id) api.tabs.update(front.id, { active: true });
      if (opened.windowId !== tab.windowId) api.windows.update(tab.windowId, { focused: true });
    }
  };
  const note = (each) => {
    created.push(each);
    match();
  };
  api.tabs.onCreated.addListener(note);
  hands.whenOpening(tab.id, () => {
    asked += 1;
    match();
  });
  return {
    made,
    stop() {
      api.tabs.onCreated.removeListener(note);
      hands.whenOpening(tab.id, null);
    },
  };
}

const commands = {
  /**
   * Shows `url` in the tab that already has its site, the one used last if several do; in a
   * new tab only when none has. A bare site ("x.com") leaves that tab on the page it is on.
   * `behind` leaves in front what the user has there; a tab another session has `taken` is passed over.
   */
  async open({ url, behind = false, taken = [] }) {
    const mine = (await api.tabs.query({}))
      .filter((tab) => /^https?:/.test(tab.url ?? '') && siteOf(tab.url) === siteOf(url) && !taken.includes(tab.id))
      .sort((one, other) => Number(other.active) - Number(one.active) || other.lastAccessed - one.lastAccessed)[0];
    if (!mine) {
      const made = await api.tabs.create({ url, active: !behind });
      if (!behind) await api.windows.update(made.windowId, { focused: true });
      return { tab: made.id, title: (await loaded(made.id)).title, was: 'opened' };
    }
    if (!behind) await bringForward(mine);
    const { pathname, search, hash } = new URL(url);
    if ((pathname === '/' && !search && !hash) || mine.url === url) {
      return { tab: mine.id, title: mine.title, was: 'there' };
    }
    await api.tabs.update(mine.id, { url });
    return { tab: mine.id, title: (await loaded(mine.id)).title, was: 'moved' };
  },

  /** Brings the tab to the front. */
  async show(input) {
    const tab = await tabOf(input);
    await bringForward(tab);
    return { title: tab.title };
  },

  /** The numbered list of what can be used on the page a command is for, or on the one `at` an address, and its text. */
  async elements(input) {
    const tab = free(await (input.at ? tabAt(input.at, input.taken) : tabOf(input)));
    return { tab: tab.id, title: tab.title, address: tab.url, ...(await inPage(tab.id, listInPage, [MOST_ITEMS])) };
  },

  /** Presses OK or Cancel on the box the page has open. */
  async answer(input) {
    const tab = await tabOf(input);
    const open = hands.box(tab.id);
    if (!open) throw new Error('The page has no box open that Solomon saw. Use the window itself.');
    await hands.answerBox(tab, Boolean(input.ok));
    return { title: tab.title, box: open.message };
  },

  async click(input) {
    const { number, right, double } = input;
    const tab = free(await tabOf(input));
    // Aimed first: what is compared before and after is the item itself, too.
    const aim = await aimAt(tab, number);
    const before = await observe(input);
    const watch = input.tab ? await watchOpened(tab) : null;
    let pressed;
    let changed;
    try {
      pressed = await hands.press(tab, aim, { right, double });
      const open = hands.box(tab.id);
      if (open) return { title: tab.title, changed: [boxWords(open)], box: open.message };
      changed = await whatChanged(before, input, watch?.made);
    } finally {
      watch?.stop();
    }
    const { askedForFile, opened } = pressed;
    const made = watch?.made.length ? await loaded(watch.made[0]) : null;
    const newTab = made ? { tab: made.id, address: made.url } : undefined;
    if (opened && !changed.length) changed.push('a new tab opened');
    // In a field, the click's whole effect is the cursor: that is not "nothing".
    if (!changed.length && aim.typed && !right) changed.push('the cursor is in it now');
    return { title: tab.title, changed, askedForFile, newTab };
  },

  /** Types into item `number`, or where the cursor is. `clear` replaces what the field holds. */
  async type(input) {
    const { number, text, clear } = input;
    const tab = free(await tabOf(input));
    if (number) await hands.press(tab, await aimAt(tab, number));
    const field = await inPage(tab.id, cursorInPage, [Boolean(clear)]);
    if (!field.typed) throw new Error('Nothing that takes typing has the cursor. Give the number of the field.');
    if (field.secret) throw new Error('That field is for a password or a code: the user types it themselves.');
    if (text) await hands.insert(tab, text);
    else if (clear) await commands.keys({ ...input, keys: 'backspace' });
    const now = await inPage(tab.id, cursorInPage, [false]);
    return { title: tab.title, field: field.name, holds: now.typed ? now.holds : null };
  },

  async keys(input) {
    const { keys } = input;
    const tab = free(await tabOf(input));
    const before = await observe(input);
    await hands.keys(tab, keys);
    // A scrolling key that moved nothing (the cursor sat where keys don't scroll) scrolls all the same.
    const way = SCROLL_KEYS[keys];
    if (way) {
      const changed = await whatChanged(before, input);
      if (changed.length) return { title: tab.title, changed };
      const { moved } = await inPage(tab.id, scrollInPage, [way]);
      const scrolled = `the page scrolled ${way}: list it again to see what is there now`;
      return {
        title: tab.title,
        changed: moved ? [scrolled] : [`this is the ${way === 'down' ? 'end' : 'top'} of the page`],
      };
    }
    return { title: tab.title, changed: await whatChanged(before, input) };
  },

  /** Gives the page files: to its request for one, or to its own file input. */
  async attach(input) {
    const { paths, files } = input;
    const tab = free(await tabOf(input));
    const before = await observe(input);
    await hands.attach(tab, { paths, files });
    return { title: tab.title, changed: await whatChanged(before, input) };
  },

  /** A picture of the page as it is now, and where each listed item is on it. */
  async picture(input) {
    const tab = free(await tabOf(input));
    return { jpeg: await hands.picture(tab), ...(await inPage(tab.id, boxesInPage)) };
  },

  /** The file of the picture that item `number` is or holds, as the site serves it to the user. */
  async image(input) {
    const { number } = input;
    const tab = free(await tabOf(input));
    const found = await inPage(tab.id, pictureInPage, [number]);
    if (found.error) throw new Error(found.error);
    // One the page made itself can only be read there; any other is fetched as the user's browser would.
    const own = /^(blob|data):/.test(found.address);
    const { base64, kind } = await (own ? inPage(tab.id, bytesInPage, [found.address]) : bytesInPage(found.address));
    return { ...found, address: own ? '' : found.address, base64, kind };
  },

  /** Starts the extension again from its files, after the app's copy of it changed. */
  async reload() {
    setTimeout(() => api.runtime.reload(), 200);
    return {};
  },
};

async function answer(body) {
  await fetch(`${SERVER}/done`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
}

let working = false;

/** Does one command and answers. The app never has two under way in one tab. */
async function doOne({ id, command, input }) {
  try {
    if (!commands[command]) throw new Error(`Solomon's extension has no "${command}". Update it.`);
    await answer({ id, result: await commands[command](input ?? {}) });
  } catch (error) {
    // The app may have closed meanwhile: then nobody waits for the answer.
    await answer({ id, error: String(error?.message ?? error) }).catch(() => {});
  }
}

/** Asks the app for the next command and starts it, then asks again: a slow page holds up no other tab. */
async function work() {
  if (working) return;
  working = true;
  for (;;) {
    try {
      // The app holds the question open until it has a command, or for a few seconds.
      // A POST: the browser names the extension (its Origin) on those, and the app lets no one else ask.
      const response = await fetch(`${SERVER}/next`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ version: api.runtime.getManifest().version }),
      });
      if (!response.ok) throw new Error(`The app answered ${response.status}.`);
      // Chrome puts an idle extension to sleep; a call to it now and then says it is in use.
      await api.runtime.getPlatformInfo();
      const next = await response.json();
      if (next.id) doOne(next);
    } catch {
      // The app is closed or starting: ask again in a moment.
      await sleep(RETRY_MS);
    }
  }
}

/** Starts asking the app for commands, done with this browser's `hands`. */
export function start(own) {
  hands = own;
  // Chrome may put an idle extension to sleep while the app is closed; this wakes it to ask again.
  api.alarms.create('ask', { periodInMinutes: 0.5 });
  api.alarms.onAlarm.addListener(work);
  api.runtime.onStartup.addListener(work);
  api.runtime.onInstalled.addListener(work);
  work();
}
