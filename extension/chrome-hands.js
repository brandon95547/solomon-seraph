// Solomon's hands in Chrome: real mouse and keyboard input, pictures and files, through
// Chrome's debugger.
import { sleep } from './api.js';
import { Cdp } from './cdp.js';
import { NO_FILE_PLACE, ONE_FILE, SEVERAL_FILE_PLACES } from './files.js';
import { parseKeys } from './keys.js';
import { findFileInput } from './page.js';

const IDLE_MS = 120_000;
// The page asks for its file a moment after the press.
const ASK_MS = 150;
const NO_FILES =
  'Chrome does not let Solomon use files. Ask the user to open chrome://extensions, press Details on Solomon and turn on "Allow access to file URLs".';

const tabs = new Map();
const opening = new Map();
let letGo = null;

chrome.debugger.onDetach.addListener(({ tabId }) => tabs.get(tabId)?.lost());
chrome.debugger.onEvent.addListener(({ tabId }, method, params) => {
  if (method === 'Page.javascriptDialogOpening') tabs.get(tabId)?.boxOpened(params);
  if (method === 'Page.javascriptDialogClosed' && tabs.has(tabId)) tabs.get(tabId).box = null;
  if (method === 'Page.windowOpen') opening.get(tabId)?.();
  if (method === 'Page.fileChooserOpened' && tabs.has(tabId)) {
    tabs.get(tabId).fileRequest = { backendNodeId: params.backendNodeId, several: params.mode === 'selectMultiple' };
  }
});
chrome.tabs.onRemoved.addListener((tabId) => tabs.delete(tabId));

/** Calls `tell` each time the page in this tab opens a window or a tab, until it is given null. */
export function whenOpening(tabId, tell) {
  if (tell) opening.set(tabId, tell);
  else opening.delete(tabId);
}

/** The debugger on this tab, let go of again once Solomon has been idle for a while. */
async function driver(tabId) {
  if (!tabs.has(tabId)) tabs.set(tabId, new Cdp(tabId));
  const cdp = tabs.get(tabId);
  await cdp.attach();
  clearTimeout(letGo);
  letGo = setTimeout(() => tabs.forEach((each) => each.detach()), IDLE_MS);
  return cdp;
}

const mouse = (cdp, type, point, extra) => cdp.send('Input.dispatchMouseEvent', { type, ...point, ...extra });

async function pressButton(cdp, point, { right = false, double = false } = {}) {
  const button = right ? 'right' : 'left';
  await mouse(cdp, 'mouseMoved', point);
  for (let clickCount = 1; clickCount <= (double ? 2 : 1); clickCount += 1) {
    await mouse(cdp, 'mousePressed', point, { button, clickCount, buttons: right ? 2 : 1 });
    await mouse(cdp, 'mouseReleased', point, { button, clickCount });
  }
}

async function fileInput(cdp) {
  const { frameTree } = await cdp.send('Page.getFrameTree');
  const { executionContextId: contextId } = await cdp.send('Page.createIsolatedWorld', { frameId: frameTree.frame.id });
  const evaluate = async (expression, returnByValue) =>
    (await cdp.send('Runtime.evaluate', { expression, contextId, returnByValue })).result;
  const { value } = await evaluate(`(${findFileInput})()`, true);
  if (!value?.found) throw new Error(NO_FILE_PLACE);
  if (value.found > 1) throw new Error(SEVERAL_FILE_PLACES);
  const { objectId } = await evaluate('fileInput', false);
  const { node } = await cdp.send('DOM.describeNode', { objectId });
  return { backendNodeId: node.backendNodeId, several: value.several };
}

/** The page's requests for a file open a file window again. */
const letFileWindows = (cdp) => cdp.send('Page.setInterceptFileChooserDialog', { enabled: false }).catch(() => {});

/** Presses there, with the page's own request for a file caught instead of a file window. */
export async function press(tab, aim, how) {
  const cdp = await driver(tab.id);
  cdp.fileRequest = null;
  await cdp.send('Page.setInterceptFileChooserDialog', { enabled: true });
  try {
    // A press that opens a box is not done until the box closes: don't wait for it.
    const pressed = pressButton(cdp, aim.point, how).then(() => sleep(ASK_MS));
    pressed.catch(() => {});
    await Promise.race([pressed, cdp.opened()]);
  } finally {
    // With a box open this would not be answered until the box closes.
    if (!cdp.box) await letFileWindows(cdp);
  }
  return { askedForFile: cdp.fileRequest !== null };
}

/** The box this tab has open, or null. */
export function box(tabId) {
  return tabs.get(tabId)?.box ?? null;
}

/** Resolves once this tab has a box open. */
export function opened(tabId) {
  return tabs.get(tabId)?.opened() ?? new Promise(() => {});
}

/** Presses the box's OK or Cancel. */
export async function answerBox(tab, ok) {
  const cdp = await driver(tab.id);
  await cdp.send('Page.handleJavaScriptDialog', { accept: ok });
  cdp.box = null;
  await letFileWindows(cdp);
}

/** Types `text` where the cursor is. */
export async function insert(tab, text) {
  await (await driver(tab.id)).send('Input.insertText', { text });
}

export async function keys(tab, combos) {
  const cdp = await driver(tab.id);
  for (const { text, commands: edits, ...key } of parseKeys(combos, { mac: true })) {
    await cdp.send('Input.dispatchKeyEvent', {
      type: text ? 'keyDown' : 'rawKeyDown',
      ...key,
      text,
      commands: edits,
    });
    await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', ...key });
  }
}

/** Gives the page files by their paths. */
export async function attach(tab, { paths }) {
  const cdp = await driver(tab.id);
  if (!(await chrome.extension.isAllowedFileSchemeAccess())) throw new Error(NO_FILES);
  const { backendNodeId, several } = cdp.fileRequest ?? (await fileInput(cdp));
  if (paths.length > 1 && !several) throw new Error(ONE_FILE);
  await cdp.send('DOM.setFileInputFiles', { files: paths, backendNodeId });
  cdp.fileRequest = null;
}

/** The page as it is now, a base64 JPEG. */
export async function picture(tab) {
  const cdp = await driver(tab.id);
  return (await cdp.send('Page.captureScreenshot', { format: 'jpeg', quality: 70 })).data;
}
