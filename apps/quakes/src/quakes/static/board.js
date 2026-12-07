// Talks to the hepta board's HTTP API (docs/protocol.md at the repo root), gently: the
// board has ~40 KB for networking and never gives memory back (see the root CLAUDE.md).
//
// - Nothing happens until the user presses Connect: opening the page never touches it.
// - Connect checks GET /api says product "Hepta" before anything is sent, then logs in
//   if the board wants a password.
// - Quakes are slow data, so they go as POST /api/magnets with hold_ms (no stream): the
//   board turns the coil off by itself, so a closed tab can't leave one on. At most one
//   request in flight and at most one per MIN_GAP_MS; while waiting, a newer update
//   replaces the older one (fast playback shows the latest quake, not a backlog).
// - Requests are serialized, so the browser reuses one keep-alive connection. Replies are
//   always read in full. Timeout 5 s; after a failure the next try waits 1, 2, 4 … 30 s.
// - Disconnect, Stop and closing the tab send POST /api/stop.
// - After connecting, requests go to the IP the board reports in /api/status, so a slow
//   .local lookup can't stall a pulse; if the IP stops answering, back to the name.
// - Bodies go as text/plain: the board parses JSON whatever the content type, and a
//   text/plain POST skips the CORS preflight (one request instead of two). With an API
//   password the Authorization header makes a preflight unavoidable.

const TIMEOUT_MS = 5000;
const MIN_GAP_MS = 1000; // "about once a second or slower: HTTP is fine"
const BACKOFF_MAX_MS = 30000;
const STORE = "hepta.board";
const PRODUCT = "Hepta";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export class Board {
  constructor(onChange) {
    this.onChange = onChange;
    this.host = ""; // as typed: name or IP
    this.addr = ""; // what requests go to: the board's IP once known
    this.state = "off"; // off | connecting | ok | auth | error
    this.detail = "";
    this.token = sessionStorage.getItem(`${STORE}.token`) || null;
    this.apiUser = "api";
    this.rttMs = null;
    this.failures = 0;
    this.busy = false;
    this.pending = null; // newest update waiting for its turn
    this.lastSent = 0; // performance.now() of the last request start
    this.sent = 0;
    this.session = 0; // bumped on connect/disconnect, so an old loop stops
    addEventListener("pagehide", () => this.state === "ok" && this.stopOnExit());
  }

  static remembered() {
    const h = localStorage.getItem(`${STORE}.host`);
    return h && h !== "magnets.local" ? h : "hepta.local"; // magnets.local was the old default
  }

  set(state, detail = "") {
    this.state = state;
    this.detail = detail;
    this.onChange?.(this);
  }

  async request(method, path, body, addr = this.addr) {
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), TIMEOUT_MS);
    const headers = {};
    if (this.token) headers.Authorization = `Bearer ${this.token}`;
    const t0 = performance.now();
    try {
      const r = await fetch(`http://${addr}${path}`, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body), // a string body is sent as text/plain
        signal: ctl.signal,
        cache: "no-store",
      });
      const text = await r.text(); // always read the whole reply
      this.rttMs = performance.now() - t0;
      let data = {};
      try {
        data = text ? JSON.parse(text) : {};
      } catch {
        /* not JSON: keep {} */
      }
      if (r.status === 401) throw Object.assign(new Error("login required"), { status: 401 });
      if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
      return data;
    } catch (e) {
      if (e.name === "AbortError") throw new Error(`no answer from ${addr} in ${TIMEOUT_MS / 1000} s`);
      if (e instanceof TypeError) throw new Error(`can't reach ${addr}`); // network / DNS / CORS
      throw e;
    } finally {
      clearTimeout(timer);
    }
  }

  async connect(host, password = null) {
    host = host.trim().replace(/^https?:\/\//, "").replace(/\/.*$/, "");
    if (!host) return this.disconnect();
    const session = ++this.session;
    this.host = this.addr = host;
    this.pending = null;
    localStorage.setItem(`${STORE}.host`, host);
    this.set("connecting", `looking for ${host}…`);
    try {
      const ident = await this.request("GET", "/api");
      if (ident.product !== PRODUCT) throw new Error(`${host} is not a ${PRODUCT} board`);
      const auth = await this.request("GET", "/api/auth");
      this.apiUser = auth.api_user || "api";
      if (password !== null && auth.api_required) {
        const r = await this.request("POST", "/api/login", { username: this.apiUser, password });
        this.token = r.token;
        sessionStorage.setItem(`${STORE}.token`, r.token);
      } else if (auth.api_required && !this.token) {
        return this.set("auth", "this board needs its API password");
      }
      const status = await this.request("GET", "/api/status");
      if (session !== this.session) return;
      const ip = status.net?.ip || status.net?.ap_ip;
      if (ip && ip !== host && !host.includes(":")) this.addr = ip; // with a port (the simulator): keep it as typed
      this.failures = 0;
      this.set("ok", this.addr === host ? host : `${host} → ${this.addr}`);
    } catch (e) {
      if (session !== this.session) return;
      if (e.status === 401) {
        this.token = null;
        sessionStorage.removeItem(`${STORE}.token`);
        return this.set("auth", password !== null ? "wrong password" : "this board needs its API password");
      }
      this.set("error", e.message);
    }
  }

  disconnect() {
    const was = this.state === "ok";
    this.session++;
    this.pending = null;
    if (was) this.stop();
    this.set("off");
  }

  // levels: 7 percents by position; holdMs: how long the board keeps them
  pulse(levels, holdMs) {
    if (this.state !== "ok") return;
    this.pending = { levels, holdMs, at: performance.now() };
    if (!this.busy) this.flush(this.session);
  }

  async flush(session) {
    this.busy = true;
    try {
      while (this.pending && session === this.session && this.state === "ok") {
        // at most one request per MIN_GAP_MS, longer after failures
        const backoff = this.failures ? Math.min(BACKOFF_MAX_MS, 1000 * 2 ** (this.failures - 1)) : 0;
        const wait = this.lastSent + Math.max(MIN_GAP_MS, backoff) - performance.now();
        if (wait > 0) {
          await sleep(wait);
          continue; // a newer update may have arrived meanwhile
        }
        const { levels, holdMs, at } = this.pending;
        this.pending = null;
        // the board holds from when it gets it: take off the time this waited
        const hold = Math.round(holdMs - (performance.now() - at));
        if (hold < 100 && levels.some((v) => v > 0)) continue; // already over
        const positions = Object.fromEntries(levels.map((v, i) => [String(i), v / 100]));
        this.lastSent = performance.now();
        try {
          await this.request("POST", "/api/magnets", { positions, hold_ms: Math.min(600000, Math.max(100, hold)) });
          this.sent++;
          this.failures = 0;
          this.onChange?.(this);
        } catch (e) {
          if (session !== this.session) return;
          if (e.status === 401) {
            this.set("auth", "login expired");
            return;
          }
          this.failures++;
          console.warn(`hepta: ${e.message} (failure ${this.failures})`);
          if (this.failures >= 2 && this.addr !== this.host) {
            this.addr = this.host; // the IP may have changed: go back to the name
            this.set("ok", `${this.host} (IP stopped answering, using the name)`);
          } else if (this.failures >= 5) {
            this.set("error", `${e.message}; press Connect to try again`);
            return;
          } else {
            this.onChange?.(this);
          }
        }
      }
    } finally {
      this.busy = false;
    }
  }

  async stop() {
    this.pending = null;
    try {
      await this.request("POST", "/api/stop", {});
    } catch {
      /* best effort; coils expire on their own after hold_ms */
    }
  }

  // Tab closing: a request that outlives the page. Coils expire after hold_ms anyway.
  stopOnExit() {
    const url = `http://${this.addr}/api/stop`;
    if (!this.token) navigator.sendBeacon?.(url, "{}");
    else fetch(url, { method: "POST", body: "{}", headers: { Authorization: `Bearer ${this.token}` }, keepalive: true }).catch(() => {});
  }
}
