// Thin fetch wrappers. Every endpoint returns either data or a structured
// {kind, title, body} error -- the UI never invents its own wording.

// Not every failure comes from our own handlers: TrustedHostMiddleware answers
// a bad Host header in text/plain, and a proxy or a dead server answers in
// whatever it likes. A SyntaxError thrown while parsing an error body would
// replace the status we do know with one nobody can act on.
async function body(response) {
  if (response.status === 204) return null;
  try {
    return await response.json();
  } catch {
    return null;
  }
}

function failure(response, payload) {
  const error = new Error(payload?.title || `HTTP ${response.status}`);
  error.status = response.status;
  error.payload = payload;
  return error;
}

async function json(response) {
  const payload = await body(response);
  if (!response.ok) throw failure(response, payload);
  return payload;
}

export const api = {
  bootstrap() {
    return fetch("/api/bootstrap").then(json);
  },

  settings(settings) {
    return fetch("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(settings),
    }).then(json);
  },

  load() {
    return fetch("/api/load", { method: "POST" }).then(json);
  },

  loadLayers() {
    return fetch("/api/load/layers", { method: "POST" }).then(json);
  },

  // Resolves to an object URL, or null when a newer request superseded this one.
  async preview() {
    const response = await fetch("/api/preview", { method: "POST" });
    if (response.status === 409) return null;
    if (!response.ok) throw failure(response, await body(response));
    return URL.createObjectURL(await response.blob());
  },

  uploadLogo(file, { force = false } = {}) {
    const form = new FormData();
    form.append("file", file);
    if (force) form.append("force", "true");
    return fetch("/api/logo", { method: "POST", body: form }).then(json);
  },

  removeLogo() {
    return fetch("/api/logo", { method: "DELETE" }).then(json);
  },

  exportPoster() {
    return fetch("/api/export", { method: "POST" }).then(json);
  },

  // No name means the output folder itself, which is what Advanced's Open
  // button asks for before the first export. The key is left out rather than
  // sent as null: the server takes an absent name as the folder and a present
  // one as a file it must confine, and those are the only two cases it has.
  reveal(name) {
    return fetch("/api/reveal", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(name ? { name } : {}),
    }).then(json);
  },

  clearCache() {
    return fetch("/api/cache/clear", { method: "POST" }).then(json);
  },

  // Named SSE events; handler is (name, payload). The EventSource is returned
  // so the caller can watch open/error -- it is never closed here, because the
  // browser's own reconnect is the recovery path.
  events(handler) {
    const source = new EventSource("/api/events");
    const names = ["geocode_start", "geocode_done", "fetch_start", "fetch_layer_done",
                   "render_start", "save_start", "font_error", "done", "error"];
    names.forEach((name) => {
      source.addEventListener(name, (event) => {
        let payload;
        try {
          payload = JSON.parse(event.data);
        } catch {
          // One malformed frame must not take the listener down with it; the
          // stream keeps delivering and the next frame is still useful.
          return;
        }
        handler(name, payload);
      });
    });
    return source;
  },
};
