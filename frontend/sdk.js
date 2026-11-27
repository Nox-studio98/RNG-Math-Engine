// SlotMath JavaScript SDK for custom frontends.
// Load with <script src="/sdk/slotmath.js"></script>; it defines window.SlotMath
// (and window.PF for provably-fair verification).
//
//   const game = await SlotMath.connect({ playerId: "p1" });
//   game.game        -> layout, strips, paylines, paytable, rtp (from the math file)
//   game.settings    -> jurisdiction-enforced UI rules (line_bets, min_round_ms, autoplay, turbo, ...)
//   const round = await game.spin(lineBet);   // server decides the outcome
//   ...animate round.base.window, round.base.line_wins, round.free_spins...
//   await game.finish(round);                 // waits min round duration, acks, refreshes balance
//
// The server is the authority: the SDK never computes outcomes.
"use strict";

const SlotMath = (() => {
  const store = {
    get(k) { try { return localStorage.getItem(k); } catch { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch { /* private mode */ } },
  };

  class SlotMathError extends Error {
    constructor(message, code, status) { super(message); this.code = code; this.status = status; }
  }

  class Client {
    constructor(apiBase, state) {
      this.apiBase = apiBase;
      this._apply(state);
      this._lastSpinAt = 0;
      this.listeners = new Set();
    }

    _apply(state) {
      this.state = state;
      this.sessionId = state.session_id;
      this.product = state.product;
      this.game = state.game;
      this.settings = state.settings;
      this.jurisdiction = state.jurisdiction;
      this.currency = state.currency;
      this.balance = state.balance;
      this.stats = state.stats;
      this.provablyFair = state.provably_fair;
      this.unfinishedRound = state.unfinished_round;
      this.demo = state.demo;
    }

    /** Subscribe to state changes (balance, stats). Returns an unsubscribe function. */
    onChange(fn) { this.listeners.add(fn); return () => this.listeners.delete(fn); }
    _emit() { for (const fn of this.listeners) { try { fn(this); } catch (e) { console.error(e); } } }

    async _call(method, path, body) {
      const res = await fetch(this.apiBase + path, {
        method, headers: body ? { "Content-Type": "application/json" } : {},
        body: body ? JSON.stringify(body) : undefined,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new SlotMathError(data.error || `HTTP ${res.status}`, data.code, res.status);
      return data;
    }

    // ------------------------------------------------------------ helpers
    get lineBets() { return this.settings.line_bets; }
    totalBet(lineBet) { return lineBet * this.game.paylines.length; }
    formatMoney(minor) {
      try {
        return new Intl.NumberFormat(undefined, { style: "currency", currency: this.currency }).format(minor / 100);
      } catch { return (minor / 100).toFixed(2) + " " + this.currency; }
    }
    /** ms the frontend must still wait before the round may end (jurisdiction min round duration). */
    minRoundRemaining() {
      return Math.max(0, this.settings.min_round_ms - (performance.now() - this._lastSpinAt));
    }
    /** Should this win be celebrated? False for losses-disguised-as-wins where the jurisdiction bans it. */
    shouldCelebrate(round) {
      return round.win > 0 && !(this.settings.no_ldw_celebration && round.win <= round.total_bet);
    }

    // ------------------------------------------------------------- play
    async spin(lineBet, requestId = (crypto.randomUUID ? crypto.randomUUID() : String(Math.random()).slice(2))) {
      if (!this.lineBets.includes(lineBet)) throw new SlotMathError(`line bet ${lineBet} not allowed`, "forbidden", 403);
      this._lastSpinAt = performance.now();
      const round = await this._call("POST", "/api/spin", { session_id: this.sessionId, line_bet: lineBet, request_id: requestId });
      this.balance = round.balance;
      this._emit();
      return round;
    }

    /** Call when the round's presentation is done. Enforces the min round duration, then acks. */
    async finish(round) {
      const wait = this.minRoundRemaining();
      if (wait > 0) await new Promise((r) => setTimeout(r, wait));
      await this._call("POST", "/api/ack", { session_id: this.sessionId, round_id: round.round_id });
      await this.refresh();
    }

    async refresh() {
      this._apply(await this._call("GET", `/api/session/${this.sessionId}`));
      this._emit();
      return this;
    }

    history(limit = 20) {
      return this._call("GET", `/api/history?session_id=${encodeURIComponent(this.sessionId)}&limit=${limit}`);
    }

    async deposit(amount) {
      const r = await this._call("POST", "/api/demo/deposit", { session_id: this.sessionId, amount });
      this.balance = r.balance;
      this._emit();
      return r.balance;
    }

    // ---------------------------------------------------- provably fair
    async rotateSeed(clientSeed = null) {
      const r = await this._call("POST", "/api/seed/rotate", { session_id: this.sessionId, client_seed: clientSeed });
      await this.refresh();
      return r;
    }
    revealedSeeds() { return this._call("GET", `/api/seeds?session_id=${encodeURIComponent(this.sessionId)}`); }

    /** Verify every round whose server seed has been revealed. Returns {ok, bad, pending, problems}. */
    async verifyAll(limit = 100) {
      const seeds = Object.fromEntries((await this.revealedSeeds()).map((s) => [s.commitment, s]));
      const out = { ok: 0, bad: 0, pending: 0, problems: [] };
      for (const r of await this.history(limit)) {
        if (!r.base || r.nonce == null) continue;
        const s = seeds[r.commitment];
        if (!s) { out.pending++; continue; }
        const res = await PF.verifyRound(this.game, r, s);
        if (res.ok) out.ok++; else { out.bad++; out.problems.push({ nonce: r.nonce, problems: res.problems }); }
      }
      return out;
    }
  }

  function productFromPath() {
    const m = location.pathname.match(/\/play\/([^/]+)\//);
    return m ? decodeURIComponent(m[1]) : null;
  }

  /**
   * Open (or resume) a session.
   * options: { playerId, product?, age?, clientSeed?, apiBase?, demoFunds? }
   * product defaults to the /play/<product>/ URL segment, then the server's default product.
   */
  async function connect(options = {}) {
    const apiBase = options.apiBase || "";
    const call = async (method, path, body) => {
      const res = await fetch(apiBase + path, {
        method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new SlotMathError(data.error || `HTTP ${res.status}`, data.code, res.status);
      return data;
    };
    let product = options.product || productFromPath();
    if (!product) product = (await call("GET", "/api/default-product")).product;
    if (!product) {
      const list = await call("GET", "/api/products");
      if (!list.length) throw new SlotMathError("no products on this server", "not_found", 404);
      product = list[0].id;
    }
    const player = options.playerId || "demo-player";
    const key = `slotmath.session.${product}.${player}`;
    let state = null;
    const saved = store.get(key);
    if (saved) { try { state = await call("GET", `/api/session/${saved}`); } catch { state = null; } }
    if (!state) {
      state = await call("POST", "/api/session", {
        player_id: player, product_id: product, age: options.age ?? null, client_seed: options.clientSeed || null,
      });
      store.set(key, state.session_id);
    }
    const client = new Client(apiBase, state);
    if (client.demo && client.balance === 0 && options.demoFunds !== 0) {
      await client.deposit(options.demoFunds || 10000);
      await client.refresh();
    }
    return client;
  }

  return { connect, Client, SlotMathError, version: "0.2.0" };
})();
