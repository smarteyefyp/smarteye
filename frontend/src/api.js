// Thin client for the SmartEye REST API. The JWT lives in localStorage.
const KEY = "smarteye_auth";

export const auth = {
  get: () => JSON.parse(localStorage.getItem(KEY) || "null"),
  set: (a) => localStorage.setItem(KEY, JSON.stringify(a)),
  clear: () => localStorage.removeItem(KEY),
};

export async function api(path, { method = "GET", json, form, raw } = {}) {
  const a = auth.get();
  const headers = a ? { Authorization: `Bearer ${a.access_token}` } : {};
  let body;
  if (json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(json);
  } else if (form) body = form;
  const r = await fetch(path, { method, headers, body });
  if (r.status === 401 && a) {
    auth.clear();
    location.href = "/login";
  }
  if (!r.ok) {
    let msg = r.statusText;
    try {
      const d = await r.json();
      msg = typeof d.detail === "string" ? d.detail : JSON.stringify(d.detail);
    } catch { /* not json */ }
    throw new Error(msg);
  }
  if (raw) return r;
  return r.status === 204 ? null : r.json();
}

export async function login(username, password) {
  const form = new URLSearchParams({ username, password });
  const r = await fetch("/api/auth/login", { method: "POST", body: form });
  if (!r.ok) throw new Error((await r.json()).detail || "login failed");
  const a = await r.json();
  auth.set(a);
  return a;
}

// <img>/<video> cannot send headers, so protected media get the token as a query param
export const media = (url) => (url ? `${url}?token=${auth.get()?.access_token}` : null);

export const fmt = (t) => (t ? new Date(t.endsWith("Z") || t.includes("+") ? t : t + "Z").toLocaleString() : "");
export const fmtTime = (t) => (t ? new Date(t.endsWith("Z") || t.includes("+") ? t : t + "Z").toLocaleTimeString() : "");
export const secs = (a, b) => Math.round((new Date(b) - new Date(a)) / 1000);

export async function download(path, filename) {
  const r = await api(path, { raw: true });
  const url = URL.createObjectURL(await r.blob());
  Object.assign(document.createElement("a"), { href: url, download: filename }).click();
  URL.revokeObjectURL(url);
}
