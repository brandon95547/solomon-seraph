// Solomon's hands in Firefox. Firefox gives an extension no debugger, so a click or a key is
// made in the page itself (page.js here), and a file arrives as its bytes, not its path.
import { api, inPage, sleep } from '../api.js';
import { NO_FILE_PLACE, ONE_FILE, SEVERAL_FILE_PLACES } from '../files.js';
import { parseKeys } from '../keys.js';
import { findFileInput } from '../page.js';
import { catchFileRequest, fileRequested, giveFilesInPage, insertInPage, keyInPage, pressInPage } from './page.js';

// The page asks for its file a moment after the press.
const ASK_MS = 150;

// The tabs whose page asked for a file when Solomon last pressed something in them.
const asking = new Set();
api.tabs.onRemoved.addListener((tabId) => asking.delete(tabId));

/** Presses there. A link meant for a new tab gets one: Firefox blocks those a script opens. */
export async function press(tab, _aim, { right = false, double = false } = {}) {
  asking.delete(tab.id);
  // In the page's own world: only there is its call for a file window seen.
  await inPage(tab.id, catchFileRequest, [], 'MAIN');
  const { address } = await inPage(tab.id, pressInPage, [{ right, double }]);
  await sleep(ASK_MS);
  // The press may have led to another page, which asked for nothing.
  const askedForFile = Boolean(await inPage(tab.id, fileRequested, [], 'MAIN').catch(() => false));
  if (askedForFile) asking.add(tab.id);
  if (address) await api.tabs.create({ url: address, openerTabId: tab.id });
  return { askedForFile, opened: Boolean(address) };
}

// Firefox gives an extension no way to see or answer a page's box.
export const box = () => null;
export const opened = () => new Promise(() => {});
export async function answerBox() {
  throw new Error("Solomon can't answer a box in Firefox. Use app 'firefox window' to click its button.");
}

/** Types `text` where the cursor is. */
export async function insert(tab, text) {
  await inPage(tab.id, insertInPage, [text]);
}

export async function keys(tab, combos) {
  for (const press of parseKeys(combos, { mac: true })) await inPage(tab.id, keyInPage, [press]);
}

/** Gives the page `files`, each `{name, kind, base64}`. */
export async function attach(tab, { files }) {
  const asked = asking.has(tab.id);
  if (!asked) {
    const { found, several } = await inPage(tab.id, findFileInput);
    if (!found) throw new Error(NO_FILE_PLACE);
    if (found > 1) throw new Error(SEVERAL_FILE_PLACES);
    if (files.length > 1 && !several) throw new Error(ONE_FILE);
  }
  const { taken } = await inPage(tab.id, giveFilesInPage, [files, asked], asked ? 'MAIN' : 'ISOLATED');
  asking.delete(tab.id);
  if (!taken) throw new Error(files.length > 1 ? ONE_FILE : NO_FILE_PLACE);
}

/** The page as it is now, a base64 JPEG. */
export async function picture(tab) {
  const address = await api.tabs.captureVisibleTab(tab.windowId, { format: 'jpeg', quality: 70 });
  return address.slice(address.indexOf(',') + 1);
}
