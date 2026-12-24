// What Solomon's extension does in any browser. The Solomon app on this Mac hands out one
// command at a time; this does it in the tab the user has in front and answers. No model is
// here. How a click, a key, a file or a picture reaches the page is the browser's own
// (`hands`: chrome-hands.js, firefox/hands.js).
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

/** The tab the user has in front, in a browser window of their own. */
async function frontTab() {
  const { id: windowId } = await api.windows.getLastFocused({ windowTypes: ['normal'] });
  const [tab] = await api.tabs.query({ active: true, windowId });
  if (!tab || !/^(https?|file):/.test(tab.url ?? '')) throw new Error(NOT_A_PAGE);
  return tab;
}

/** The page and the tab in front, as one thing to compare. A page that is loading has nothing to say yet. */
async function observe() {
  const tab = await frontTab().catch(() => null);
  const page = tab && (await inPage(tab.id, observeInPage).catch(() => null));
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

/** What became different since `before`: watched until something does, then left to finish. */
async function whatChanged(before) {
  const end = Date.now() + WATCH_MS;
  for (;;) {
    let found = differences(before, await observe());
    if (found.length) {
      await sleep(SETTLE_MS);
      found = differences(before, await observe());
      if (found.length) return found;
    }
    if (Date.now() > end) return [];
    await sleep(LOOK_EVERY_MS);
  }
}

/** Brings item `number` into view and says where it is, or throws why it can't be pressed. */
async function aimAt(tab, number) {
  const aim = await inPage(tab.id, aimInPage, [number]);
  if (aim.error) throw new Error(aim.error);
  return aim;
}

const siteOf = (address) => new URL(address).hostname.replace(/^www\./, '');

/** Waits, a few seconds at most, until a tab has loaded. */
async function loaded(tabId) {
  for (let tries = 0; tries < 40; tries += 1) {
    await sleep(200);
    const tab = await api.tabs.get(tabId);
    if (tab.status === 'complete') return tab;
  }
  return api.tabs.get(tabId);
}

const commands = {
  /**
   * Shows `url` in the tab that already has its site, the one used last if several do; in a
   * new tab only when none has. A bare site ("x.com") leaves that tab on the page it is on.
   */
  async open({ url }) {
    const mine = (await api.tabs.query({}))
      .filter((tab) => /^https?:/.test(tab.url ?? '') && siteOf(tab.url) === siteOf(url))
      .sort((one, other) => Number(other.active) - Number(one.active) || other.lastAccessed - one.lastAccessed)[0];
    if (!mine) {
      const made = await api.tabs.create({ url });
      await api.windows.update(made.windowId, { focused: true });
      return { title: (await loaded(made.id)).title, was: 'opened' };
    }
    await api.tabs.update(mine.id, { active: true });
    await api.windows.update(mine.windowId, { focused: true });
    const { pathname, search, hash } = new URL(url);
    if ((pathname === '/' && !search && !hash) || mine.url === url) return { title: mine.title, was: 'there' };
    await api.tabs.update(mine.id, { url });
    return { title: (await loaded(mine.id)).title, was: 'moved' };
  },

  /** The numbered list of what can be used on the page in front, and its text. */
  async elements() {
    const tab = await frontTab();
    return { title: tab.title, address: tab.url, ...(await inPage(tab.id, listInPage, [MOST_ITEMS])) };
  },

  async click({ number, right, double }) {
    const tab = await frontTab();
    // Aimed first: what is compared before and after is the item itself, too.
    const aim = await aimAt(tab, number);
    const before = await observe();
    const { askedForFile, opened } = await hands.press(tab, aim, { right, double });
    const changed = await whatChanged(before);
    if (opened && !changed.length) changed.push('a new tab opened');
    // In a field, the click's whole effect is the cursor: that is not "nothing".
    if (!changed.length && aim.typed && !right) changed.push('the cursor is in it now');
    return { title: tab.title, changed, askedForFile };
  },

  /** Types into item `number`, or where the cursor is. `clear` replaces what the field holds. */
  async type({ number, text, clear }) {
    const tab = await frontTab();
    if (number) await hands.press(tab, await aimAt(tab, number));
    const field = await inPage(tab.id, cursorInPage, [Boolean(clear)]);
    if (!field.typed) throw new Error('Nothing that takes typing has the cursor. Give the number of the field.');
    if (field.secret) throw new Error('That field is for a password or a code: the user types it themselves.');
    if (text) await hands.insert(tab, text);
    else if (clear) await commands.keys({ keys: 'backspace' });
    const now = await inPage(tab.id, cursorInPage, [false]);
    return { title: tab.title, field: field.name, holds: now.typed ? now.holds : null };
  },

  async keys({ keys }) {
    const tab = await frontTab();
    const before = await observe();
    await hands.keys(tab, keys);
    // A scrolling key that moved nothing (the cursor sat where keys don't scroll) scrolls all the same.
    const way = SCROLL_KEYS[keys];
    if (way) {
      const changed = await whatChanged(before);
      if (changed.length) return { title: tab.title, changed };
      const { moved } = await inPage(tab.id, scrollInPage, [way]);
      const scrolled = `the page scrolled ${way}: list it again to see what is there now`;
      return {
        title: tab.title,
        changed: moved ? [scrolled] : [`this is the ${way === 'down' ? 'end' : 'top'} of the page`],
      };
    }
    return { title: tab.title, changed: await whatChanged(before) };
  },

  /** Gives the page files: to its request for one, or to its own file input. */
  async attach({ paths, files }) {
    const tab = await frontTab();
    const before = await observe();
    await hands.attach(tab, { paths, files });
    return { title: tab.title, changed: await whatChanged(before) };
  },

  /** A picture of the page as it is now, and where each listed item is on it. */
  async picture() {
    const tab = await frontTab();
    return { jpeg: await hands.picture(tab), ...(await inPage(tab.id, boxesInPage)) };
  },

  /** The file of the picture that item `number` is or holds, as the site serves it to the user. */
  async image({ number }) {
    const tab = await frontTab();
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

/** Asks the app for the next command, does it, answers, and asks again. */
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
      const { id, command, input } = await response.json();
      if (!id) continue;
      try {
        if (!commands[command]) throw new Error(`Solomon's extension has no "${command}". Update it.`);
        await answer({ id, result: await commands[command](input ?? {}) });
      } catch (error) {
        await answer({ id, error: String(error?.message ?? error) });
      }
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
