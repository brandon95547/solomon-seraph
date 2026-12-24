// The browser's own functions, under the one name both Chrome and Firefox answer to.
export const api = globalThis.browser ?? globalThis.chrome;

export const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/** Runs `func` in the page: in the extension's own world of it, or with `world` MAIN in the page's. */
export async function inPage(tabId, func, args = [], world = 'ISOLATED') {
  const [{ result }] = await api.scripting.executeScript({ target: { tabId }, func, args, world });
  return result;
}
