// Petit client pour l'API Django (même origine) : cookies de session, jeton CSRF, JSON,
// et messages d'erreur traduits (en / fr / ar). Aucune donnée de compte n'est gardée dans le navigateur.
(() => {
  const BASE = "/api/v1/";
  const CSRF_COOKIE = "sa7ni_csrftoken";
  const t = (k, v) => I18N.t(k, v);

  // ----- Bandeau d'erreurs JS : seulement en mode développement (DEBUG côté serveur) -----
  const early = [];
  let devBanner = false;
  const banner = msg => {
    let b = document.getElementById("jsErr");
    if (!b) { b = document.createElement("div"); b.id = "jsErr"; document.body.prepend(b); }
    b.textContent = msg;
  };
  addEventListener("error", e => {
    if (!(e instanceof ErrorEvent)) return;                 // ignore les images cassées, etc.
    const msg = "JS error: " + e.message + " (line " + e.lineno + ")";
    devBanner ? banner(msg) : early.push(msg);
  });

  const cookie = name => {
    const hit = document.cookie.split("; ").find(c => c.startsWith(name + "="));
    return hit ? decodeURIComponent(hit.slice(name.length + 1)) : "";
  };

  class ApiError extends Error {
    constructor(status, code, message, fields, retryAfter) {
      super(message);
      this.status = status; this.code = code; this.fields = fields || null; this.retryAfter = retryAfter;
    }
  }

  // Codes d'erreur du serveur -> clés i18n (sinon : message du serveur, déjà localisé par Django)
  const CODE_KEYS = {
    invalid_credentials: "a.wrong", email_exists: "a.exists", name_required: "a.name",
    title_required: "err.title", image_invalid: "err.imgFmt", image_type: "err.imgType",
    image_too_large: "err.imgSize", wrong_password: "pw.wrong", invalid_token: "reset.invalid",
    locked_out: "err.locked", message_required: "help.err", already_imported: "err.generic",
  };
  const firstFieldError = fields => {
    for (const k in fields || {}) {
      const v = fields[k];
      const item = Array.isArray(v) ? v.find(x => x && x.code) : null;
      if (item) return item;
    }
    return null;
  };
  function messageFor(status, err) {
    if (status === 0) return t("err.network");
    const item = err.code === "validation_error" ? firstFieldError(err.fields) : err;
    if (item && CODE_KEYS[item.code]) return t(CODE_KEYS[item.code]);
    if (status === 401) return t("err.401");
    if (status === 403) return t("err.403");
    if (status === 404) return t("err.404");
    if (status === 429) return t("err.429");
    if (status >= 500) return t("err.server");
    return (item && item.message) || t("err.generic");
  }

  async function ensureCsrf(force) {
    if (!force && cookie(CSRF_COOKIE)) return;
    await fetch(BASE + "auth/csrf/", { credentials: "same-origin", headers: { Accept: "application/json" } });
  }

  async function request(method, path, opts = {}) {
    const { json, form, query, signal, auth401 = true, retried = false } = opts;
    const url = new URL(BASE + path.replace(/^\//, ""), location.origin);
    for (const k in query || {}) if (query[k] !== "" && query[k] != null) url.searchParams.set(k, query[k]);
    const headers = { Accept: "application/json", "Accept-Language": I18N.lang };
    let body;
    if (json !== undefined) { headers["Content-Type"] = "application/json"; body = JSON.stringify(json); }
    else if (form) body = form;                               // multipart : le navigateur met la frontière
    let res;
    try {
      if (!/^(GET|HEAD)$/.test(method)) { await ensureCsrf(); headers["X-CSRFToken"] = cookie(CSRF_COOKIE); }
      res = await fetch(url, { method, headers, body, credentials: "same-origin", signal });
    } catch (e) {
      if (e.name === "AbortError") throw e;
      throw new ApiError(0, "network", t("err.network"));
    }
    if (res.status === 204 || res.status === 202) return null;
    let data = null;
    try { data = await res.json(); } catch (e) { /* réponse non JSON (proxy, 502...) */ }
    if (res.ok) return data;
    const err = (data && data.error) || {};
    if (res.status === 403 && err.code === "csrf_failed" && !retried) {   // jeton expiré : on en reprend un
      await ensureCsrf(true);
      return request(method, path, { ...opts, retried: true });
    }
    if (res.status === 401 && auth401 && API.onUnauthorized) API.onUnauthorized();
    throw new ApiError(res.status, err.code || "http_" + res.status, messageFor(res.status, err), err.fields, err.retry_after);
  }

  let configP = null;
  window.API = {
    ApiError,
    onUnauthorized: null,
    get: (p, o) => request("GET", p, o),
    post: (p, json, o) => request("POST", p, { ...o, json }),
    put: (p, json, o) => request("PUT", p, { ...o, json }),
    patch: (p, json, o) => request("PATCH", p, { ...o, json }),
    del: (p, o) => request("DELETE", p, o),
    send: (method, p, form, o) => request(method, p, { ...o, form }),       // multipart/form-data
    message: e => (e instanceof ApiError ? e.message : t("err.generic")),
    config() {
      if (!configP) configP = request("GET", "config/", { auth401: false }).then(c => {
        if (c && c.debug) { devBanner = true; early.forEach(banner); }
        return c;
      }).catch(() => ({}));
      return configP;
    },
  };
  API.config();
})();
