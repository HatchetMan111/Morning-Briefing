async function handle(res) {
  const json = await res.json().catch(() => ({}));
  if (!res.ok) {
    // FastAPI-422 liefert detail als Array von Objekten – nicht "[object Object]" zeigen
    let msg = json.error || res.statusText || `HTTP ${res.status}`;
    if (typeof json.detail === "string" && json.detail) msg = json.detail;
    else if (Array.isArray(json.detail) && json.detail.length)
      msg = json.detail.map((d) => d.msg || JSON.stringify(d)).join("; ");
    throw new Error(msg);
  }
  return json;
}

function qs(params = {}) {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") sp.set(k, v);
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

const jsonPost = (url, body) => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  latest: () => fetch("/api/briefing/latest").then(handle),
  briefings: () => fetch("/api/briefings").then(handle),
  briefing: (date) => fetch(`/api/briefings/${encodeURIComponent(date)}`).then(handle),
  llm: () => fetch("/api/llm").then(handle),
  run: () => fetch("/api/run", { method: "POST" }).then(handle),
  runStatus: () => fetch("/api/run").then(handle),
  status: () => fetch("/api/status").then(handle),
  feedback: () => fetch("/api/feedback").then(handle),
  addFeedback: (kind, text) =>
    fetch("/api/feedback", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind, text }),
    }).then(handle),
  alerts: () => fetch("/api/alerts").then(handle),
  addAlert: (term, source_filter) =>
    fetch("/api/alerts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ term, source_filter }),
    }).then(handle),
  deleteAlert: (id) => fetch(`/api/alerts/${id}`, { method: "DELETE" }).then(handle),
  priceWatch: () => fetch("/api/price-watch").then(handle),
  addPriceWatch: (query, threshold) =>
    fetch("/api/price-watch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, threshold }),
    }).then(handle),
  deletePriceWatch: (id) =>
    fetch(`/api/price-watch/${id}`, { method: "DELETE" }).then(handle),
  marketHistory: (label, days = 14) =>
    fetch(`/api/market-history/${encodeURIComponent(label)}?days=${days}`).then(handle),
  config: () => fetch("/api/config").then(handle),
  saveConfig: (yaml) =>
    fetch("/api/config", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ yaml }),
    }).then(handle),
  env: () => fetch("/api/env").then(handle),
  saveEnv: (env) =>
    fetch("/api/env", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ env }),
    }).then(handle),
  // Gefilterte Briefing-Ansichten (Anzeigezeit-Filter)
  latestFiltered: (params = {}) => fetch(`/api/briefing/latest${qs(params)}`).then(handle),
  briefingFiltered: (date, params = {}) =>
    fetch(`/api/briefings/${encodeURIComponent(date)}${qs(params)}`).then(handle),
  items: (date, params = {}) =>
    fetch(`/api/briefings/${encodeURIComponent(date)}/items${qs(params)}`).then(handle),
  exportUrl: (date, format = "json") =>
    `/api/briefings/${encodeURIComponent(date)}/export${qs({ format })}`,
  deleteBriefing: (date) =>
    fetch(`/api/briefings/${encodeURIComponent(date)}`, { method: "DELETE" }).then(handle),
  search: (params = {}) => fetch(`/api/search${qs(params)}`).then(handle),
  runSection: (section) => fetch(`/api/run/${encodeURIComponent(section)}`, { method: "POST" }).then(handle),
  runs: (limit = 20) => fetch(`/api/runs${qs({ limit })}`).then(handle),
  health: () => fetch("/api/health").then(handle),
  sources: () => fetch("/api/sources").then(handle),
  schedule: () => fetch("/api/schedule").then(handle),
  stats: (days = 30) => fetch(`/api/stats${qs({ days })}`).then(handle),
  notifyTest: () => fetch("/api/notify/test", { method: "POST" }).then(handle),
  deleteFeedback: (id) => fetch(`/api/feedback/${id}`, { method: "DELETE" }).then(handle),
  // Strukturierte Settings (Overrides ohne YAML-Umbau)
  settings: () => fetch("/api/settings").then(handle),
  patchSettings: (body) =>
    fetch("/api/settings", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }).then(handle),
  resetSettings: () => fetch("/api/settings", { method: "DELETE" }).then(handle),
  // Profil (Interessenkontext)
  profile: () => fetch("/api/profile").then(handle),
  saveProfile: (content) =>
    fetch("/api/profile", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content }),
    }).then(handle),
  // Preferences & Ansichten
  preferences: () => fetch("/api/preferences").then(handle),
  savePreferences: (body) =>
    fetch("/api/preferences", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }).then(handle),
  views: () => fetch("/api/views").then(handle),
  createView: (name, filter) => fetch("/api/views", jsonPost("/api/views", { name, filter })).then(handle),
  deleteView: (id) => fetch(`/api/views/${id}`, { method: "DELETE" }).then(handle),
  // Filter-Regeln (Block/Boost)
  filters: () => fetch("/api/filters").then(handle),
  addFilter: (type, term, source_filter = "*") =>
    fetch("/api/filters", jsonPost("/api/filters", { type, term, source_filter })).then(handle),
  deleteFilter: (id) => fetch(`/api/filters/${id}`, { method: "DELETE" }).then(handle),
  // Pro-Item-Feedback & Status
  itemFeedback: (kind, item) =>
    fetch("/api/items/feedback", jsonPost("/api/items/feedback", {
      kind, item_id: item.url || undefined, url: item.url || undefined,
      title: item.title, source: item.source,
    })).then(handle),
  itemState: (item_id, body) =>
    fetch("/api/items/state", jsonPost("/api/items/state", { item_id, ...body })).then(handle),
  itemStates: () => fetch("/api/items/states").then(handle),
  unreadCount: (date) => fetch(`/api/items/unread-count${qs({ date })}`).then(handle),
};
