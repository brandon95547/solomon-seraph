// The local Solomon server: where it is and how to authenticate.

const getSettings = (): { apiUrl?: string; apiKey?: string } => {
  try {
    return JSON.parse(localStorage.getItem('openjarvis-settings') || '{}');
  } catch {
    return {};
  }
};

const getBase = (): string => {
  const settingsUrl = getSettings().apiUrl;
  if (settingsUrl) return settingsUrl.replace(/\/+$/, '');
  return import.meta.env.VITE_API_URL || '';
};

// Resolve the local server API key (OPENJARVIS_API_KEY). When `solomon serve`
// is started with a key, AuthMiddleware 401s every /v1 request that lacks a
// Bearer token — so the frontend must send it (#266). Sourced from the saved
// settings blob, with an optional build-time env override.
// Returns '' when unset, so a keyless local server keeps working unchanged.
export const getApiKey = (): string => {
  const saved = getSettings().apiKey;
  if (saved) return String(saved);
  return import.meta.env.VITE_OPENJARVIS_API_KEY || '';
};

// Build request headers with the Bearer Authorization token when a local key
// is configured, merging any caller-supplied headers. Adds no Authorization
// header when no key is set, so keyless local dev is byte-for-byte unchanged.
export const authHeaders = (
  extra: Record<string, string> = {},
): Record<string, string> => {
  const key = getApiKey();
  return key ? { ...extra, Authorization: `Bearer ${key}` } : { ...extra };
};

// Centralized fetch for the local server: prepends getBase() and injects the
// Bearer auth header (when a key is set) on every call.
export const apiFetch = (path: string, init: RequestInit = {}): Promise<Response> => {
  const headers = authHeaders(
    (init.headers as Record<string, string> | undefined) ?? {},
  );
  return fetch(`${getBase()}${path}`, { ...init, headers });
};

/** The JSON a route answers with, or null when the server is down or refuses. */
export async function getJson<T>(path: string, init: RequestInit = {}): Promise<T | null> {
  try {
    const r = await apiFetch(path, init);
    return r.ok ? ((await r.json()) as T) : null;
  } catch {
    return null;
  }
}

/** POST a JSON body. Rejects when the server can't be reached. */
export const postJson = (path: string, body: unknown, init: RequestInit = {}): Promise<Response> =>
  apiFetch(path, {
    ...init,
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
