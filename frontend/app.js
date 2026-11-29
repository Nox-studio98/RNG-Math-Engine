// Slot frontend. Game-agnostic: layout, strips, paytable and rules come from the server.
// The server decides every outcome; this file only presents it, and enforces the
// jurisdiction's UI rules (min round duration, autoplay/turbo, LDW, net position, clock).
"use strict";

const $ = (s) => document.querySelector(s);
const el = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
    else if (k === "style") e.style.cssText = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v);
  }
  for (const k of kids.flat()) e.append(k instanceof Node ? k : document.createTextNode(String(k)));
  return e;
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---------------------------------------------------------------- symbols
const SYMBOLS = {
  W: { label: "WILD", c: "linear-gradient(135deg,#ffd76a,#e89b0c)", fg: "#3a2400" },
  S: { label: "★", c: "linear-gradient(135deg,#ff8ad1,#a23ee8)" },
  H1: { label: "♦", c: "linear-gradient(135deg,#ff6b6b,#b3122e)" },
  H2: { label: "♥", c: "linear-gradient(135deg,#ff9a62,#c2410c)" },
  H3: { label: "♣", c: "linear-gradient(135deg,#5eead4,#0f766e)" },
  M1: { label: "♠", c: "linear-gradient(135deg,#93c5fd,#1d4ed8)" },
  M2: { label: "●", c: "linear-gradient(135deg,#c4b5fd,#6d28d9)" },
  L1: { label: "A", c: "#39406b" },
  L2: { label: "K", c: "#353b62" },
  L3: { label: "Q", c: "#31375a" },
  L4: { label: "J", c: "#2d3352" },
  M: { label: "×", c: "radial-gradient(circle at 35% 30%,#fff4b0,#f5a623 55%,#b86b00)", fg: "#3a2400" },
};
function symInfo(code) {
  if (SYMBOLS[code]) return SYMBOLS[code];
  let h = 0;
  for (const ch of code) h = (h * 31 + ch.charCodeAt(0)) % 360;
  return { label: code.slice(0, 3), c: `hsl(${h} 45% 38%)` };
}
function symNode(code, cls = "cell") {
  const s = symInfo(code);
  const inner = el("div", { class: "sym", style: `--c:${s.c};--fg:${s.fg || "#fff"}` }, s.label);
  return el("div", { class: `${cls} sym-${code}`, "data-sym": code }, inner);
}

// ---------------------------------------------------------------- state
const st = {
  products: [], product: null, session: null, game: null, settings: null,
  betIdx: 0, busy: false, autoplay: 0, lastRealityCheck: Date.now(), clockOffset: 0,
};

async function api(method, path, body) {
  const res = await fetch(path, {
    method, headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(data.error || `HTTP ${res.status}`);
    err.code = data.code; err.status = res.status;
    throw err;
  }
  return data;
}

function money(minor) {
  const cur = (st.session && st.session.currency) || "EUR";
  try {
    return new Intl.NumberFormat(undefined, { style: "currency", currency: cur }).format(minor / 100);
  } catch {
    return (minor / 100).toFixed(2) + " " + cur;
  }
}

let toastTimer;
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.add("hidden"), 4000);
}

// ---------------------------------------------------------------- lobby
async function loadLobby() {
  st.products = await api("GET", "/api/products");
  const m = location.pathname.match(/\/play\/([^/]+)\//);
  if (m) st.products = st.products.filter((p) => p.id === decodeURIComponent(m[1]));
  const box = $("#products");
  box.innerHTML = "";
  st.products.forEach((p, i) => {
    const b = el("button", { class: "product", role: "radio", "aria-checked": i === 0 ? "true" : "false", "data-id": p.id },
      el("strong", {}, `${p.jurisdiction} — ${p.jurisdiction_name}`),
      el("small", {}, `${p.game} · ${p.currency} · RNG: ${p.rng === "provably_fair" ? "provably fair" : "CSPRNG"}`),
      p.frontend === "custom" && !m ? el("a", { href: p.play_url, class: "custom-link", onclick: (e) => e.stopPropagation() }, "Mở frontend riêng của game →") : "");
    b.addEventListener("click", () => {
      box.querySelectorAll(".product").forEach((x) => x.setAttribute("aria-checked", "false"));
      b.setAttribute("aria-checked", "true");
      $(".lobby-card .pf-only").classList.toggle("hidden", p.rng !== "provably_fair");
    });
    box.append(b);
  });
  if (st.products[0]) $(".lobby-card .pf-only").classList.toggle("hidden", st.products[0].rng !== "provably_fair");
}

function selectedProduct() {
  const b = $("#products [aria-checked='true']");
  return b && b.dataset.id;
}

async function start() {
  $("#lobby-error").textContent = "";
  const pid = selectedProduct();
  const player = $("#player").value.trim();
  if (!pid || !player) { $("#lobby-error").textContent = "Chọn sản phẩm và nhập mã người chơi."; return; }
  const key = `slot.session.${pid}.${player}`;
  let state = null;
  const saved = safeGet(key);
  if (saved) {
    try { state = await api("GET", `/api/session/${saved}`); } catch { state = null; }
  }
  try {
    if (!state) {
      const age = $("#age").value ? Number($("#age").value) : null;
      const cs = $("#client-seed").value.trim() || null;
      state = await api("POST", "/api/session", { player_id: player, product_id: pid, age, client_seed: cs });
      safeSet(key, state.session_id);
    }
    if (state.demo && state.balance === 0) {
      await api("POST", "/api/demo/deposit", { session_id: state.session_id, amount: 10000 });
      state = await api("GET", `/api/session/${state.session_id}`);
    }
  } catch (e) {
    $("#lobby-error").textContent = e.message;
    return;
  }
  enterGame(state);
}
function safeGet(k) { try { return localStorage.getItem(k); } catch { return null; } }
function safeSet(k, v) { try { localStorage.setItem(k, v); } catch { /* private mode */ } }

// ---------------------------------------------------------------- game setup
function enterGame(state) {
  st.session = state;
  st.game = state.game;
  st.settings = state.settings;
  st.clockOffset = Date.now() / 1000 - state.stats.now;
  st.lastRealityCheck = Date.now();
  const bets = st.settings.line_bets;
  st.betIdx = Math.max(0, bets.indexOf(st.settings.default_line_bet));

  $("#lobby").classList.add("hidden");
  $("#game").classList.remove("hidden");
  $("#game-name").textContent = st.game.name;
  $("#juris-badge").textContent = state.jurisdiction.code;
  $("#juris-badge").title = state.jurisdiction.name;
  $("#rtp-badge").textContent = st.settings.display_rtp ? `RTP ${(st.game.rtp * 100).toFixed(2)}%` : "";
  $("#rtp-badge").classList.toggle("hidden", !st.settings.display_rtp);
  $("#session-time").classList.toggle("hidden", !st.settings.display_session_time);
  $("#net-position").classList.toggle("hidden", !st.settings.display_net_position);
  $("#autoplay").classList.toggle("hidden", !st.settings.autoplay);
  $("#turbo-wrap").classList.toggle("hidden", !st.settings.turbo);
  $("#deposit").classList.toggle("hidden", !state.demo);
  document.querySelectorAll("#game .pf-only").forEach((x) => x.classList.toggle("hidden", !state.provably_fair));

  buildReels(initialWindow());
  renderModes();
  updateMeters(state.balance, 0);
  updateStats(state.stats);
  tickClock();

  if (state.unfinished_round) {
    recoverRound(state.unfinished_round);
  } else if (!bets.length) {
    banner("Không có mức cược nào phù hợp giới hạn cược cho người chơi này.");
    $("#spin").disabled = true;
  }
}

function initialWindow() {
  const g = st.game;
  return Array.from({ length: g.rows }, (_, r) => Array.from({ length: g.reels }, (_, i) => g.strips[i][r % g.strips[i].length]));
}

function buildReels(window) {
  const g = st.game;
  const reels = $("#reels");
  reels.innerHTML = "";
  // fit any board (5x3 .. 8x8+) into the viewport
  const cell = Math.max(30, Math.min(92,
    Math.floor((Math.min(globalThis.innerWidth, 980) - 48) / g.reels),   // (the parameter shadows `window`)
    Math.floor((globalThis.innerHeight * 0.58) / g.rows)));
  reels.style.setProperty("--cell", `${cell}px`);
  reels.style.gridTemplateColumns = `repeat(${g.reels}, var(--cell))`;
  reels.style.setProperty("--rows", g.rows);
  for (let i = 0; i < g.reels; i++) {
    const strip = el("div", { class: "strip" });
    for (let r = 0; r < g.rows; r++) strip.append(symNode(window[r][i]));
    reels.append(el("div", { class: "reel", "data-reel": i }, strip));
  }
  sizeOverlay();
}

function sizeOverlay() {
  const r = $("#reels").getBoundingClientRect();
  const svg = $("#lines-overlay");
  svg.setAttribute("viewBox", `0 0 ${r.width} ${r.height}`);
  svg.setAttribute("width", r.width);
  svg.setAttribute("height", r.height);
}
window.addEventListener("resize", sizeOverlay);

function lineBet() { return st.settings.line_bets[st.betIdx]; }
function totalBet() { return lineBet() * st.game.bet_multiplier; }

function updateMeters(balance, win) {
  if (balance != null) { st.session.balance = balance; $("#balance").textContent = money(balance); }
  if (win != null) $("#win").textContent = money(win);
  $("#bet").textContent = st.settings.line_bets.length ? money(totalBet()) : "—";
  $("#bet-down").disabled = st.busy || st.betIdx <= 0;
  $("#bet-up").disabled = st.busy || st.betIdx >= st.settings.line_bets.length - 1;
}

function updateStats(stats) {
  st.session.stats = stats;
  const n = stats.net_position;
  const np = $("#net-position");
  np.textContent = `Lãi/lỗ phiên: ${n >= 0 ? "+" : ""}${money(n)}`;
  np.className = n >= 0 ? "ok" : "bad";
  if (!st.settings.display_net_position) np.classList.add("hidden");
}

function tickClock() {
  if (!st.session || !st.session.stats) return;
  const secs = Math.max(0, Math.floor(Date.now() / 1000 - st.clockOffset - st.session.stats.started));
  const hh = String(Math.floor(secs / 3600)).padStart(2, "0");
  const mm = String(Math.floor((secs % 3600) / 60)).padStart(2, "0");
  const ss = String(secs % 60).padStart(2, "0");
  $("#session-time").textContent = `Thời gian phiên ${hh}:${mm}:${ss}`;
  const rc = st.session.jurisdiction.reality_check_minutes;
  if (rc && Date.now() - st.lastRealityCheck > rc * 60000 && !st.busy) realityCheck();
}
setInterval(tickClock, 1000);

function banner(msg) {
  const b = $("#banner");
  b.textContent = msg || "";
  b.classList.toggle("hidden", !msg);
}

// ---------------------------------------------------------------- reels animation
function clearHits() {
  document.querySelectorAll(".cell.hit, .cell.dim").forEach((c) => c.classList.remove("hit", "dim"));
  $("#lines-overlay").innerHTML = "";
  $("#win-pop").classList.add("hidden");
}

async function animateTo(window, duration) {
  const g = st.game;
  const cell = $(".reel").getBoundingClientRect().height / g.rows;
  const jobs = [];
  for (let i = 0; i < g.reels; i++) {
    const reel = document.querySelector(`.reel[data-reel='${i}']`);
    const old = reel.querySelector(".strip");
    const prev = Array.from(old.children).slice(-g.rows).map((c) => c.dataset.sym);
    const strip = el("div", { class: "strip" });
    const filler = 8 + i * 3;
    const src = g.strips[i];
    const startIdx = Math.floor(Math.random() * src.length);
    for (let r = 0; r < g.rows; r++) strip.append(symNode(window[r][i]));
    for (let k = 0; k < filler; k++) strip.append(symNode(src[(startIdx + k) % src.length]));
    for (const s of prev) strip.append(symNode(s));
    const travel = (filler + g.rows) * cell;
    strip.style.transform = `translateY(${-travel}px)`;
    old.replaceWith(strip);
    const d = duration * (0.55 + 0.45 * (i + 1) / g.reels);
    jobs.push(new Promise((resolve) => {
      requestAnimationFrame(() => requestAnimationFrame(() => {
        strip.style.transition = `transform ${d}ms cubic-bezier(.2,.7,.25,1.05)`;
        strip.style.transform = "translateY(0)";
      }));
      setTimeout(() => {
        // collapse to just the visible window
        while (strip.children.length > g.rows) strip.lastChild.remove();
        strip.style.transition = "none";
        resolve();
      }, d + 30);
    }));
  }
  await Promise.all(jobs);
}

function cellAt(row, reel) {
  return document.querySelector(`.reel[data-reel='${reel}'] .strip`).children[row];
}

function showWins(spin, celebrate) {
  const g = st.game;
  const svg = $("#lines-overlay");
  svg.innerHTML = "";
  const hits = new Set();
  const rr = $("#reels").getBoundingClientRect();
  for (const w of spin.line_wins) {
    const pts = g.paylines[w.line].map((row, reel) => {
      const c = cellAt(row, reel).getBoundingClientRect();
      return `${c.left - rr.left + c.width / 2},${c.top - rr.top + c.height / 2}`;
    });
    const pl = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
    pl.setAttribute("points", pts.join(" "));
    svg.append(pl);
    w.positions.forEach(([r, i]) => hits.add(`${r},${i}`));
  }
  spin.scatter.positions.forEach(([r, i]) => { if (spin.scatter.win > 0 || spin.awarded) hits.add(`${r},${i}`); });
  if (hits.size) {
    for (let r = 0; r < g.rows; r++) for (let i = 0; i < g.reels; i++) {
      cellAt(r, i).classList.add(hits.has(`${r},${i}`) ? "hit" : "dim");
    }
  }
  const parts = spin.line_wins.map((w) => `Line ${w.line + 1}: ${w.count}× ${symInfo(w.symbol).label} = ${money(w.win)}`);
  if (spin.scatter.win) parts.push(`${spin.scatter.count}× ${symInfo(g.scatter).label} = ${money(spin.scatter.win)}`);
  if (spin.awarded) parts.push(`+${spin.awarded} free spins`);
  $("#win-info").textContent = parts.join(" · ") || " ";
  if (celebrate && spin.win > 0) {
    const pop = $("#win-pop");
    pop.textContent = money(spin.win);
    pop.classList.remove("hidden");
  }
}

// Present a full round. Never shorter than the jurisdiction's minimum round duration.
async function present(round, startedAt) {
  if (round.kind === "engine") return presentEngine(round, startedAt, 0);
  const s = st.settings;
  const turbo = s.turbo && $("#turbo").checked;
  const spinMs = turbo ? 550 : 1300;
  const ldwBlocked = s.no_ldw_celebration && round.win <= round.total_bet;
  clearHits();
  $("#fs-bar").classList.add("hidden");
  await playSpin(round.base, spinMs, turbo, !ldwBlocked && round.free_spins.length === 0, 0);
  updateMeters(null, round.base.win);

  if (round.free_spins.length) {
    let total = round.base.awarded;
    let acc = round.base.win;
    banner(`FREE SPINS! ${total} lượt, mọi thắng x${round.multiplier}`);
    await sleep(turbo ? 700 : 1600);
    for (let k = 0; k < round.free_spins.length; k++) {
      const f = round.free_spins[k];
      $("#fs-bar").textContent = `Free spin ${k + 1} / ${total} · x${round.multiplier} · Thắng: ${money(acc)}`;
      $("#fs-bar").classList.remove("hidden");
      clearHits();
      await playSpin(f, turbo ? 450 : 1000, turbo, false, acc);
      acc += f.win;
      total += f.awarded;
      updateMeters(null, Math.min(acc, round.win));
      if (f.awarded) banner(`Retrigger! +${f.awarded} lượt`);
      await sleep(f.win || f.awarded ? (turbo ? 500 : 1100) : (turbo ? 150 : 350));
    }
    banner(round.max_win_reached ? `MAX WIN! Ván kết thúc ở mức thắng tối đa ${money(round.win)}` :
      `Free spins kết thúc — tổng thắng ${money(round.win)}`);
    $("#fs-bar").classList.add("hidden");
  } else if (round.max_win_reached) {
    banner(`MAX WIN ${money(round.win)}`);
  }
  updateMeters(null, round.win);
  if (round.free_spins.length && !ldwBlocked && round.win > 0) {
    const pop = $("#win-pop");
    pop.textContent = money(round.win);
    pop.classList.remove("hidden");
  }
  const remaining = s.min_round_ms - (performance.now() - startedAt);
  if (remaining > 0) await sleep(remaining);
}

// ---------------------------------------------------------------- grid / cascade presentation
function labelMults(mults) {
  for (const [r, c, v] of mults || []) {
    const cell = cellAt(r, c);
    if (cell) cell.querySelector(".sym").textContent = `×${v}`;
  }
}

function setBoard(window, mults, dropRows) {
  // rebuild every column at once; new cells drop in from above
  const g = st.game;
  for (let i = 0; i < g.reels; i++) {
    const strip = el("div", { class: "strip" });
    for (let r = 0; r < g.rows; r++) {
      const n = symNode(window[r][i]);
      if (dropRows && dropRows[i] > r) n.classList.add("drop");
      strip.append(n);
    }
    document.querySelector(`.reel[data-reel='${i}'] .strip`).replaceWith(strip);
  }
  labelMults(mults);
}

function showGridStep(step, acc) {
  const svg = $("#lines-overlay");
  svg.innerHTML = "";
  const hits = new Set(step.wins.flatMap((w) => w.positions.map(([r, c]) => `${r},${c}`)));
  const g = st.game;
  for (let r = 0; r < g.rows; r++) for (let c = 0; c < g.reels; c++) {
    cellAt(r, c).classList.add(hits.has(`${r},${c}`) ? "hit" : "dim");
  }
  const unit = { cluster: "cụm", anywhere: "×", ways: "reel", lines: "liên tiếp" }[g.pay_type] || "";
  const parts = step.wins.map((w) => `${w.size} ${unit} ${symInfo(w.symbol).label}${w.ways > 1 ? ` (${w.ways} ways)` : ""} = ${money(w.win)}`);
  $("#win-info").textContent = (step.multiplier > 1 ? `Cascade ×${step.multiplier}: ` : "") + parts.join(" · ");
  updateMeters(null, acc);
}

async function playSpin(spin, spinMs, turbo, celebrate, before) {
  await animateTo(spin.window, spinMs);
  if (!spin.steps) {                      // classic line game
    showWins(spin, celebrate);
    return;
  }
  labelMults(spin.initial_mults);
  let acc = before;
  for (let k = 0; k < spin.steps.length; k++) {
    const st_ = spin.steps[k];
    clearHits();
    showGridStep(st_, (acc += st_.win));
    await sleep(turbo ? 350 : 800);
    if (!st.game.cascade) break;
    // pop the winning cells, then let the board fall
    document.querySelectorAll(".cell.hit").forEach((c) => c.classList.add("pop"));
    await sleep(turbo ? 120 : 250);
    const next = k + 1 < spin.steps.length ? spin.steps[k + 1] : null;
    const removed = Array(st.game.reels).fill(0);
    const cells = new Set(st_.wins.flatMap((w) => w.positions.map(([r, c]) => `${r},${c}`)));
    for (const key of cells) removed[Number(key.split(",")[1])] += 1;
    clearHits();
    setBoard(next ? next.grid : spin.final, next ? next.mults : spin.final_mults, removed);
    await sleep(turbo ? 180 : 330);
  }
  if (spin.symbol_multiplier > 1) {
    banner(`Multiplier ×${spin.symbol_multiplier}: ${money(spin.cascade_win)} → ${money(spin.win - spin.scatter.win)}`);
    await sleep(turbo ? 500 : 1200);
  }
  if (spin.scatter.count) {
    for (const [r, c] of spin.scatter.positions) cellAt(r, c).classList.add("hit");
  }
  if (celebrate && spin.win > 0) {
    const pop = $("#win-pop");
    pop.textContent = money(spin.win);
    pop.classList.remove("hidden");
  }
}

// ---------------------------------------------------------------- slotengine games: event player
// Every engine round is a list of events; the server decided everything, the client only plays it.
const ENG = { hold: null };

function roleOf(sym) { return ((st.game.symbols || {})[sym] || {}).role; }

function cellLabel(sym, value, coin) {
  if (value == null) return null;
  const role = roleOf(sym);
  if (role === "coin") return money(value * coin);
  if (role === "wild") return `W×${value}`;
  return `×${value}`;
}

function engBoard(ev, coin, opts = {}) {
  const b = ev.board;
  if (!b) return;
  const reels = $("#reels");
  const maxRows = Math.max(...b.map((c) => c.length));
  const cell = Math.max(28, Math.min(92, Math.floor((Math.min(globalThis.innerWidth, 980) - 48) / b.length),
    Math.floor((globalThis.innerHeight * 0.58) / maxRows)));
  reels.innerHTML = "";
  reels.style.setProperty("--cell", `${cell}px`);
  reels.style.setProperty("--rows", maxRows);
  reels.style.gridTemplateColumns = `repeat(${b.length}, var(--cell))`;
  const vals = {}, counts = {}, sticky = new Set();
  (ev.values || []).forEach((v) => (vals[`${v.row},${v.reel}`] = v.value));
  (ev.counts || []).forEach((v) => (counts[`${v.row},${v.reel}`] = v.count));
  (ev.sticky || []).forEach((v) => sticky.add(`${v.row},${v.reel}`));
  b.forEach((col, c) => {
    const strip = el("div", { class: "strip" });
    const h = (cell * maxRows) / Math.max(1, col.length);
    col.forEach((sym, r) => {
      const key = `${r},${c}`;
      const n = symNode(sym);
      n.style.height = `${h}px`;
      n.dataset.pos = key;
      const lab = cellLabel(sym, vals[key], coin);
      if (lab) n.querySelector(".sym").textContent = lab;
      if (counts[key] > 1) n.querySelector(".sym").textContent += ` ×${counts[key]}`;
      if (sticky.has(key)) n.classList.add("sticky");
      if (opts.drop && opts.drop.has(key)) n.classList.add("drop");
      strip.append(n);
    });
    const reel = el("div", { class: "reel", "data-reel": c, style: `height:${cell * maxRows}px` }, strip);
    if (ev.active && !ev.active[c]) reel.classList.add("inactive");
    reels.append(reel);
  });
  sizeOverlay();
}

function engHighlight(positions) {
  const hit = new Set(positions.map((p) => `${p.row},${p.reel}`));
  document.querySelectorAll("#reels .cell").forEach((n) => n.classList.toggle("hit", hit.has(n.dataset.pos)));
  document.querySelectorAll("#reels .cell").forEach((n) => n.classList.toggle("dim", hit.size > 0 && !hit.has(n.dataset.pos)));
}

function holdRender(coin) {
  const H = ENG.hold;
  const board = [];
  for (let c = 0; c < H.cols; c++) {
    const col = [];
    for (let r = 0; r < H.rows; r++) col.push(H.cells[`${r},${c}`] ? "C" : "·");
    board.push(col);
  }
  const values = Object.entries(H.cells).map(([k, v]) => ({ row: +k.split(",")[0], reel: +k.split(",")[1], value: v.value }));
  engBoard({ board, values }, coin);
  for (const [k, v] of Object.entries(H.cells)) {
    const n = document.querySelector(`#reels .cell[data-pos="${k}"] .sym`);
    if (n && v.kind !== "coin") n.textContent = v.kind.replace("jackpot:", "") + (v.value ? ` ${money(v.value * coin)}` : "");
  }
}

function prizeText(p, coin) {
  const [k, a] = String(p).split(":");
  return { credits: () => money(+a * coin), multiplier: () => `×${a}`, feature: () => `bonus ${a}`,
           jackpot: () => `${a}`, collect: () => "KẾT THÚC", respin: () => "quay lại" }[k]?.() || p;
}

async function presentEngine(round, startedAt, from) {
  const coin = round.coin;
  const turbo = st.settings.turbo && $("#turbo").checked;
  const T = (ms) => sleep(turbo ? ms / 2 : ms);
  const ldwBlocked = st.settings.no_ldw_celebration && round.win <= round.total_bet;
  if (from === 0) { clearHits(); $("#fs-bar").classList.add("hidden"); banner(""); }
  for (let i = from; i < round.events.length; i++) {
    const e = round.events[i];
    switch (e.type) {
      case "reveal":
        engBoard(e, coin, { drop: new Set(e.board.flatMap((col, c) => col.map((_, r) => `${r},${c}`))) });
        await T(e.gameType === "basegame" ? 650 : 450);
        break;
      case "winInfo": {
        engHighlight(e.wins.flatMap((w) => w.positions));
        $("#win-info").textContent = e.wins.map((w) => `${w.kind}× ${symInfo(w.symbol).label}${w.meta && w.meta.ways > 1 ? ` (${w.meta.ways} ways)` : ""} = ${money(w.win * coin)}`).join(" · ")
          + (e.multiplier > 1 ? `  (×${e.multiplier})` : "");
        await T(750);
        break;
      }
      case "tumbleBoard": {
        document.querySelectorAll("#reels .cell.hit").forEach((n) => n.classList.add("pop"));
        await T(230);
        const fresh = new Set();
        e.board.forEach((col, c) => { const k = e.explodingSymbols.filter((x) => x.reel === c).length; for (let r = 0; r < k; r++) fresh.add(`${r},${c}`); });
        engBoard(e, coin, { drop: fresh });
        await T(330);
        break;
      }
      case "setTumbleWin": case "setWin": updateMeters(null, e.amount * coin); break;
      case "setTotalWin": case "finalWin": updateMeters(null, e.amount * coin); break;
      case "updateGlobalMult": banner(`Hệ số ×${e.globalMult}`); await T(400); break;
      case "applyMultiplier": banner(`Hệ số ×${e.multiplier}: ${money(e.before * coin)} → ${money(e.amount * coin)}`); await T(1000); break;
      case "freeSpinTrigger": banner(`FREE SPINS! ${e.totalFs} lượt`); await T(1300); break;
      case "updateFreeSpin": $("#fs-bar").textContent = `Free spin ${e.amount} / ${e.total}`; $("#fs-bar").classList.remove("hidden"); break;
      case "freeSpinRetrigger": banner(`Retrigger +${e.added} lượt`); await T(700); break;
      case "bonusExtend": banner(`Gia hạn +${e.added} lượt`); await T(600); break;
      case "bonusUpgrade": banner(`Nâng cấp bonus: cấp ${e.level}, hệ số ×${e.multiplier}`); await T(900); break;
      case "bonusMultiplier": banner(`Nhân cuối bonus ×${e.multiplier}`); await T(900); break;
      case "freeSpinEnd": $("#fs-bar").classList.add("hidden"); banner(`Free spins kết thúc: ${money(e.amount * coin)}`); await T(900); break;
      case "holdTrigger":
        ENG.hold = { cols: st.game.cols, rows: st.game.rows, cells: {} };
        e.coins.forEach((x) => (ENG.hold.cells[`${x.row},${x.reel}`] = { kind: "coin", value: x.value }));
        holdRender(coin); banner(`HOLD & WIN: ${e.respins} lượt respin`); await T(1100); break;
      case "addCoins":
        e.coins.forEach((x) => (ENG.hold.cells[`${x.row},${x.reel}`] = { kind: x.kind, value: x.value }));
        holdRender(coin); await T(450); break;
      case "expandReel": if (ENG.hold && e.rows) { ENG.hold.rows = e.rows; holdRender(coin); } banner("Mở rộng reel"); await T(500); break;
      case "updateRespins": $("#fs-bar").textContent = `Respin còn ${e.left}`; $("#fs-bar").classList.remove("hidden"); await T(250); break;
      case "collect": banner(`Thu coin: ${money(e.amount * coin)}`); await T(900); break;
      case "holdEnd": ENG.hold = null; $("#fs-bar").classList.add("hidden"); break;
      case "pickStart": banner(`Chọn ô: ${e.tiles} ô`); await T(700); break;
      case "pickReveal": banner(`Ô ${e.index + 1}: ${prizeText(e.prize, coin)}`); await T(650); break;
      case "pickEnd": banner(`Pick: ${money(e.amount * coin)}`); await T(700); break;
      case "wheelSpin": banner(`Vòng quay → ${prizeText(e.segment, coin)}`); await T(1400); break;
      case "ladderStep": banner(e.result === "fall" ? "Rơi khỏi thang!" : `Thang: bậc ${e.level} (${money(e.prize * coin)})`); await T(600); break;
      case "survivalRound": banner(`Vòng ${e.round}: còn ${e.lives} mạng, +${money(e.prize * coin)}`); await T(600); break;
      case "stageStart": banner(`Giai đoạn ${e.stage}`); await T(700); break;
      case "bonusBranch": banner(`Nhánh bonus ${e.path}`); await T(700); break;
      case "updateCountdown": $("#fs-bar").textContent = `Mục tiêu ${e.progress}/${e.goal} (còn ${e.left} lượt)`; break;
      case "collectionUpdate": $("#win-info").textContent = `Thu thập: ${e.count}/${e.target}`; break;
      case "collectionReward": banner("Phần thưởng thu thập!"); await T(800); break;
      case "jackpotWin": banner(`JACKPOT ${e.tier}: ${money(e.amount * coin)}`); await T(1600); break;
      case "gambleResult": banner(e.win ? `Gamble thắng: ${money(e.amount * coin)}` : "Gamble thua"); await T(900); break;
      case "wincap": banner(`MAX WIN ${money(e.amount * coin)}`); await T(1200); break;
      case "bonusBuy": banner(`Mua bonus: ${e.feature}`); await T(600); break;
      case "decision": break;
      default:
        if (e.board) { engBoard(e, coin); banner(engLabel(e)); await T(600); }
        else if (engLabel(e)) { banner(engLabel(e)); await T(500); }
    }
  }
  if (round.pending) return engineDecision(round, startedAt);
  if (round.win > 0 && !ldwBlocked) {
    const pop = $("#win-pop");
    pop.textContent = money(round.win);
    pop.classList.remove("hidden");
  }
  const remaining = st.settings.min_round_ms - (performance.now() - startedAt);
  if (remaining > 0) await sleep(remaining);
}

function engLabel(e) {
  return ({ addWilds: "Wild ngẫu nhiên!", megaWild: "Mega wild!", spawnWilds: "Wild lan ra!", expandWild: "Wild mở rộng!",
    mysteryReveal: `Mystery → ${e.symbol}`, transformSymbols: "Biến đổi symbol", upgradeSymbols: "Nâng cấp symbol",
    downgradeSymbols: "Hạ cấp symbol", mergeSymbols: "Gộp symbol", splitSymbols: "Symbol đôi", cloneSymbol: "Nhân bản symbol",
    migrateSymbols: "Symbol di chuyển", removeSymbols: "Loại bỏ symbol", substituteSymbols: "Thay thế symbol",
    swapReels: "Đổi reel", reorderReels: "Xếp lại reel", nudgeReels: "Nudge!", bonusReel: `Bonus reel: ${e.result}`,
    reelModifier: `Modifier: ${e.modifier}`, stickySymbols: "Symbol dính", walkSymbols: "Wild di chuyển",
    lockReels: "Khoá reel", unlockReel: "Mở reel ẩn!", evolveSymbols: "Symbol tiến hoá", updateStreak: e.count > 1 ? `Chuỗi thắng ${e.count}` : "",
    respinTrigger: `Respin ×${e.respins}`, bonusRespin: "Respin miễn phí", countdownReward: "Đạt mục tiêu!", fullBoard: "FULL BOARD!" })[e.type] ?? "";
}

function engineDecision(round, startedAt) {
  const p = round.pending;
  return new Promise((resolve) => {
    const box = el("div", {}, el("h2", {}, p.prompt || "Lựa chọn"),
      el("p", { class: "muted" }, p.cost ? `Giá: ${money(p.cost)}` : ""));
    const row = el("div", { style: "display:flex;gap:8px;flex-wrap:wrap" });
    for (const o of p.options) {
      row.append(el("button", { class: "btn", onclick: async () => {
        closePanel();
        try {
          const next = await api("POST", "/api/decide", { session_id: st.session.session_id, round_id: round.round_id, choice: o });
          await presentEngine(next, startedAt, round.events.length);
          Object.assign(round, next);
        } catch (err) { toast(err.message); }
        resolve();
      } }, String(o)));
    }
    box.append(row);
    openPanel(box);
  });
}

function renderModes() {
  const box = $("#modes");
  box.innerHTML = "";
  st.mode = "base";
  const g = st.game;
  if (g.kind !== "engine" || !st.settings.feature_buy) return;
  for (const [name, m] of Object.entries(g.modes || {})) {
    if (!m.start) continue;
    box.append(el("button", { class: "btn small", onclick: () => {
      if (st.busy) return;
      if (!confirm(`Mua ${m.start} với giá ${money(totalBet() * m.cost)}?`)) return;
      st.mode = name;
      doSpin();
    } }, `Mua ${m.start} ×${m.cost}`));
  }
}

// ---------------------------------------------------------------- spin flow
function setBusy(b) {
  st.busy = b;
  $("#spin").disabled = b && !st.autoplay;
  $("#back").disabled = b;
  updateMeters();
}

async function doSpin() {
  if (st.busy) return;
  if (!st.settings.line_bets.length) return;
  if (st.session.balance < totalBet()) { toast("Số dư không đủ cho mức cược này."); stopAutoplay(); return; }
  setBusy(true);
  banner("");
  const t0 = performance.now();
  let round;
  try {
    round = await api("POST", "/api/spin", {
      session_id: st.session.session_id, line_bet: lineBet(), request_id: crypto.randomUUID(), mode: st.mode || "base",
    });
    st.mode = "base";
  } catch (e) {
    setBusy(false);
    stopAutoplay();
    toast(e.code === "min_round_duration" ? "Vui lòng chờ — thời gian tối thiểu mỗi vòng theo quy định." : e.message);
    return;
  }
  updateMeters(st.session.balance - round.total_bet, 0);
  await present(round, t0);
  await finishRound(round);
  setBusy(false);
  if (st.autoplay > 0) {
    st.autoplay -= 1;
    $("#autoplay").textContent = `Dừng (${st.autoplay})`;
    if (st.autoplay > 0) setTimeout(doSpin, 250); else stopAutoplay();
  }
}

async function finishRound(round) {
  try {
    await api("POST", "/api/ack", { session_id: st.session.session_id, round_id: round.round_id });
    const s = await api("GET", `/api/session/${st.session.session_id}`);
    st.session.provably_fair = s.provably_fair;
    updateMeters(s.balance, null);
    updateStats(s.stats);
    if (round.status !== "COMPLETED") banner("Tiền thắng đang được ghi nhận — hệ thống sẽ tự hoàn tất.");
  } catch (e) {
    toast(e.message);
  }
}

async function recoverRound(round) {
  setBusy(true);
  banner("Khôi phục ván chơi chưa hiển thị xong…");
  await sleep(600);
  await present(round, performance.now());
  await finishRound(round);
  setBusy(false);
  if (!round.free_spins.length) banner("Đã khôi phục ván chơi trước.");
}

function stopAutoplay() {
  st.autoplay = 0;
  $("#autoplay").textContent = "Tự quay";
  $("#spin").disabled = st.busy;
}

function startAutoplay() {
  if (st.autoplay) { stopAutoplay(); return; }
  const max = st.settings.max_autoplay_rounds || 100;
  const n = Math.min(max, Number(prompt(`Số vòng tự quay (tối đa ${max}):`, Math.min(10, max))) || 0);
  if (n > 0) {
    st.autoplay = n;
    $("#autoplay").textContent = `Dừng (${n})`;
    doSpin();
  }
}

function realityCheck() {
  st.lastRealityCheck = Date.now();
  stopAutoplay();
  const s = st.session.stats;
  const mins = Math.floor((Date.now() / 1000 - st.clockOffset - s.started) / 60);
  openPanel(el("div", {},
    el("h2", {}, "Kiểm tra thực tế (reality check)"),
    el("p", {}, `Bạn đã chơi ${mins} phút, ${s.rounds} vòng.`),
    el("p", {}, `Tổng cược ${money(s.total_bet)} · Tổng thắng ${money(s.total_win)} · Lãi/lỗ ${money(s.net_position)}`),
    el("div", { style: "display:flex;gap:10px" },
      el("button", { class: "btn primary", onclick: closePanel }, "Tiếp tục chơi"),
      el("button", { class: "btn", onclick: () => { closePanel(); backToLobby(); } }, "Rời game"))));
}

// ---------------------------------------------------------------- panels
function openPanel(content) {
  const body = $("#panel-body");
  body.innerHTML = "";
  body.append(content);
  $("#panel").classList.remove("hidden");
}
function closePanel() { $("#panel").classList.add("hidden"); }

function miniWindow(window, hitsList = []) {
  const hits = new Set(hitsList.map(([r, i]) => `${r},${i}`));
  const g = el("div", { class: "mini", style: `grid-template-columns:repeat(${window[0].length},26px)` });
  window.forEach((row, r) => row.forEach((sym, i) => {
    const s = symInfo(sym);
    g.append(el("span", { class: hits.has(`${r},${i}`) ? "hit" : "", style: `--c:${s.c};--fg:${s.fg || "#fff"}` }, s.label));
  }));
  return g;
}

function gridPaytable() {
  const g = st.game;
  const coin = lineBet();
  const tiers = [...new Set(Object.values(g.paytable).flatMap((p) => Object.keys(p).map(Number)))].sort((a, b) => a - b);
  const unit = { cluster: "cụm ≥", anywhere: "số lượng ≥", ways: "reel", lines: "liên tiếp" }[g.pay_type];
  const rows = Object.entries(g.paytable).map(([sym, p]) =>
    el("tr", {}, el("td", {}, miniWindow([[sym]])), ...tiers.map((k) => el("td", {}, p[k] ? money(p[k] * coin) : "—"))));
  const mech = {
    cluster: `Cụm từ ${g.min_size} symbol giống nhau nối ${g.adjacency === 8 ? "ngang, dọc hoặc chéo" : "ngang hoặc dọc (không tính chéo)"}.`,
    anywhere: `Từ ${g.min_size} symbol giống nhau ở bất kỳ đâu trên bàn.`,
    ways: "Các reel liền nhau từ trái sang, mọi hàng; nhân số ways.",
    lines: `${g.paylines.length} line, trái sang phải.`,
  }[g.pay_type];
  const parts = [
    el("h2", {}, `Bảng thưởng — ${g.cols}×${g.rows}`),
    el("p", {}, mech),
    el("p", { class: "muted" }, `Theo tổng cược ${money(totalBet())}.`),
    el("table", {}, el("tr", {}, el("th", {}, "Symbol"), ...tiers.map((k) => el("th", {}, `${unit} ${k}`))), ...rows),
  ];
  if (g.cascade) parts.push(el("p", {}, `Cascade: symbol thắng biến mất, symbol mới rơi xuống và tính tiếp. Hệ số theo bước: ${g.cascade_multipliers.map((m) => "×" + m).join(" → ")}.`));
  if (g.wild) parts.push(el("p", {}, `${symInfo(g.wild).label} là wild, tham gia mọi cụm.`));
  if (g.multiplier_symbol) parts.push(el("p", {}, `${symInfo(g.multiplier_symbol.symbol).label} mang hệ số (${g.multiplier_symbol.values.map((v) => "×" + v).join(", ")}); cuối spin, nếu có thắng, các hệ số được ${g.multiplier_symbol.combine === "add" ? "cộng lại" : "nhân với nhau"} rồi nhân vào tiền thắng cascade.`));
  if (g.scatter) parts.push(el("p", {}, `${symInfo(g.scatter).label} scatter đếm trên bàn cuối: ${Object.entries(g.scatter_pays).map(([k, v]) => `${k}+ = ${money(v * coin)}`).join(", ")}.`));
  if (g.free_spins) parts.push(el("p", {}, `Free spins: ${Object.entries(g.free_spins.awards).map(([k, v]) => `${k} scatter → ${v} lượt`).join(", ")}${g.free_spins.persistent_multiplier ? "; hệ số cascade giữ nguyên giữa các lượt free spin" : ""}.`));
  if (g.max_win_x) parts.push(el("p", {}, `Thắng tối đa ${g.max_win_x.toLocaleString()}× tổng cược mỗi ván.`));
  if (st.settings.display_rtp) parts.push(el("p", {}, g.rtp_simulated
    ? `RTP: ${(g.rtp * 100).toFixed(2)}% (mô phỏng, khoảng tin cậy 99% ${(g.rtp_ci[0] * 100).toFixed(2)}–${(g.rtp_ci[1] * 100).toFixed(2)}%).`
    : `RTP lý thuyết: ${(g.rtp * 100).toFixed(2)}%.`));
  return el("div", {}, ...parts);
}

function enginePaytable() {
  const g = st.game;
  const coin = lineBet() / (g.credit_unit || 1);
  const parts = [el("h2", {}, `Bảng thưởng — ${g.name}`), el("p", { class: "muted" }, `Theo tổng cược ${money(totalBet())}.`)];
  const label = { lines: "line", ways: "reel liên tiếp (ways)", cluster: "cụm ≥", anywhere: "số lượng ≥", adjacent: "liền kề", scatter: "scatter" };
  for (const p of g.pays) {
    if (p.type === "scatter") {
      parts.push(el("p", {}, `${symInfo(p.symbol).label} scatter: ` + Object.entries(p.pays).map(([k, v]) => `${k}+ = ${money(v * coin)}`).join(", ")));
      continue;
    }
    const tiers = [...new Set(Object.values(p.paytable).flatMap((t) => Object.keys(t).map(Number)))].sort((a, b) => a - b);
    parts.push(el("h3", {}, `${label[p.type] || p.type}${p.direction && p.direction !== "ltr" ? ` (${p.direction === "both" ? "hai chiều" : "phải sang trái"})` : ""}`));
    parts.push(el("table", {}, el("tr", {}, el("th", {}, "Symbol"), ...tiers.map((k) => el("th", {}, String(k)))),
      ...Object.entries(p.paytable).map(([sym, t]) => el("tr", {}, el("td", {}, miniWindow([[sym]])), ...tiers.map((k) => el("td", {}, t[k] ? money(t[k] * coin) : "—"))))));
  }
  if (g.features.length) parts.push(el("p", {}, "Tính năng: " + g.features.map((f) => `${f.name} (${f.type})`).join(", ")));
  if (g.max_win_x) parts.push(el("p", {}, `Thắng tối đa ${g.max_win_x.toLocaleString()}× tổng cược mỗi ván.`));
  if (st.settings.display_rtp) parts.push(el("p", {}, `RTP: ${(g.rtp * 100).toFixed(2)}% (mô phỏng, 99%: ${(g.rtp_ci[0] * 100).toFixed(2)}–${(g.rtp_ci[1] * 100).toFixed(2)}%).`));
  return el("div", {}, ...parts);
}

function paytablePanel() {
  const g = st.game;
  if (g.kind === "engine") return enginePaytable();
  if (g.kind === "grid") return gridPaytable();
  const lb = lineBet();
  const counts = Array.from({ length: g.reels }, (_, k) => k + 1).filter((k) => Object.values(g.paytable).some((p) => p[k]));
  const rows = Object.entries(g.paytable).map(([sym, pays]) =>
    el("tr", {}, el("td", {}, miniWindow([[sym]])), ...counts.map((k) => el("td", {}, pays[k] ? money(pays[k] * lb) : "—"))));
  const parts = [
    el("h2", {}, "Bảng thưởng"),
    el("p", { class: "muted" }, g.kind === "grid"
      ? `Giá trị theo cược hiện tại (tổng ${money(totalBet())}).`
      : `Giá trị theo cược hiện tại (${money(lb)}/line, ${g.paylines.length} line, tổng ${money(totalBet())}).`),
    el("table", {}, el("tr", {}, el("th", {}, "Symbol"), ...counts.map((k) => el("th", {}, `${k} liên tiếp`))), ...rows),
  ];
  if (g.wild) parts.push(el("p", {}, `${symInfo(g.wild).label} là wild, thay cho mọi symbol trừ ${symInfo(g.scatter).label}.`));
  if (g.scatter) {
    const sp = Object.entries(g.scatter_pays).map(([k, v]) => `${k}× = ${money(v * totalBet())}`).join(", ");
    parts.push(el("p", {}, `${symInfo(g.scatter).label} scatter trả ở bất kỳ vị trí nào: ${sp}.`));
  }
  if (g.free_spins) {
    const aw = Object.entries(g.free_spins.awards).map(([k, v]) => `${k} scatter → ${v} lượt`).join(", ");
    parts.push(el("p", {}, `Free spins: ${aw}. Mọi thắng x${g.free_spins.multiplier}. ${g.free_spins.retrigger ? "Có thể retrigger." : ""}`));
  }
  if (g.max_win_x) parts.push(el("p", {}, `Thắng tối đa mỗi ván: ${g.max_win_x.toLocaleString()}× tổng cược. Khi đạt mức này ván kết thúc ngay.`));
  parts.push(el("p", {}, "Line trả từ trái sang phải bắt đầu từ reel 1, mỗi line chỉ trả thắng cao nhất. Thắng của line và scatter được cộng lại. Lỗi máy làm vô hiệu mọi lượt chơi và tiền thắng."));
  if (st.settings.display_rtp) parts.push(el("p", {}, `RTP lý thuyết: ${(g.rtp * 100).toFixed(2)}%.`));
  const lines = el("div", { style: "display:flex;flex-wrap:wrap;gap:10px" });
  g.paylines.forEach((line, j) => {
    const w = Array.from({ length: g.rows }, (_, r) => Array.from({ length: g.reels }, (_, i) => (line[i] === r ? "■" : "·")));
    const box = el("div", { class: "mini", style: `grid-template-columns:repeat(${g.reels},14px)` });
    w.forEach((row) => row.forEach((c) => box.append(el("span", { style: `width:14px;height:14px;font-size:9px;--c:${c === "■" ? "#f5c542" : "#2a2f52"}` }, ""))));
    lines.append(el("div", {}, el("small", { class: "muted" }, `Line ${j + 1}`), el("br"), box));
  });
  parts.push(el("h3", {}, "Paylines"), lines);
  return el("div", {}, ...parts);
}

async function historyPanel() {
  const rows = await api("GET", `/api/history?session_id=${encodeURIComponent(st.session.session_id)}&limit=30`);
  const wrap = el("div", {}, el("h2", {}, "Lịch sử ván chơi (game recall)"));
  if (!rows.length) wrap.append(el("p", { class: "muted" }, "Chưa có ván nào."));
  for (const r of rows) {
    const when = new Date(r.created * 1000).toLocaleString();
    const head = `${when} · cược ${money(r.total_bet)} · thắng ${money(r.win || 0)}` +
      (r.free_spins && r.free_spins.length ? ` · ${r.free_spins.length} free spins` : "") +
      (r.status !== "COMPLETED" ? ` · ${r.status}${r.void_reason ? " (" + r.void_reason + ")" : ""}` : "");
    const d = el("details", {}, el("summary", {}, head));
    if (r.kind === "engine") {
      const rev = (r.events || []).find((e) => e.type === "reveal");
      if (rev) d.append(miniWindow(rev.board[0].map((_, row) => rev.board.map((col) => col[row] ?? ""))));
      d.append(el("p", { class: "muted" }, `features: ${(r.features || []).join(", ") || "—"} · ${r.events.length} events` + (r.pending ? " · đang chờ quyết định" : "")));
      d.append(el("p", { class: "mono muted" }, `round ${r.round_id}` + (r.nonce != null ? ` · nonce ${r.nonce}` : "")));
    } else if (r.base) {
      const hits = r.base.line_wins.flatMap((w) => w.positions);
      d.append(el("div", {}, el("small", { class: "muted" }, "Base spin"), el("br"), miniWindow(r.base.window, hits)));
      r.free_spins.forEach((f, k) => {
        d.append(el("div", {}, el("small", { class: "muted" }, `Free spin ${k + 1} · ${money(f.win)}`), el("br"),
          miniWindow(f.window, f.line_wins.flatMap((w) => w.positions))));
      });
      d.append(el("p", { class: "mono muted" }, `round ${r.round_id}` + (r.nonce != null ? ` · nonce ${r.nonce} · commitment ${r.commitment}` : "") + ` · config ${r.config.slice(0, 16)}`));
    }
    wrap.append(d);
  }
  return wrap;
}

async function fairPanel() {
  const pf = st.session.provably_fair;
  const seeds = await api("GET", `/api/seeds?session_id=${encodeURIComponent(st.session.session_id)}`);
  const result = el("div", {});
  const input = el("input", { placeholder: "client seed mới (tuỳ chọn)", maxlength: "64" });
  const wrap = el("div", {},
    el("h2", {}, "Provably fair"),
    el("p", {}, "Server cam kết bằng SHA-256(server seed) trước khi bạn chơi. Mỗi ván dùng HMAC-SHA256(server seed, client seed:nonce). Khi đổi seed, server công bố seed cũ để bạn tự xác minh mọi ván ngay trong trình duyệt."),
    el("table", {},
      el("tr", {}, el("th", {}, "Commitment hiện tại"), el("td", { class: "mono" }, pf.commitment)),
      el("tr", {}, el("th", {}, "Client seed"), el("td", { class: "mono" }, pf.client_seed)),
      el("tr", {}, el("th", {}, "Nonce kế tiếp"), el("td", {}, pf.next_nonce))),
    el("p", {}),
    el("div", { style: "display:flex;gap:8px;flex-wrap:wrap" }, input,
      el("button", { class: "btn", onclick: async () => {
        try {
          const r = await api("POST", "/api/seed/rotate", { session_id: st.session.session_id, client_seed: input.value.trim() || null });
          st.session.provably_fair = { commitment: r.next.commitment, client_seed: r.next.client_seed, next_nonce: 0 };
          openPanel(await fairPanel());
        } catch (e) { toast(e.message); }
      } }, "Đổi seed & công bố seed cũ"),
      el("button", { class: "btn primary", style: "width:auto", onclick: () => verifyAll(seeds, result) }, "Xác minh mọi ván")),
    el("h3", {}, "Seed đã công bố"));
  if (!seeds.length) wrap.append(el("p", { class: "muted" }, "Chưa có. Đổi seed để công bố seed hiện tại."));
  for (const s of seeds) {
    wrap.append(el("p", { class: "mono" }, `commitment ${s.commitment}\nseed ${s.server_seed}\nclient ${s.client_seed} · ${s.nonces_used} ván`));
  }
  wrap.append(result);
  return wrap;
}

async function verifyAll(seeds, out) {
  out.innerHTML = "";
  const byCommit = Object.fromEntries(seeds.map((s) => [s.commitment, s]));
  const rows = await api("GET", `/api/history?session_id=${encodeURIComponent(st.session.session_id)}&limit=100`);
  let ok = 0, bad = 0, skipped = 0;
  for (const r of rows) {
    if (!r.base || r.nonce == null) continue;
    const s = byCommit[r.commitment];
    if (!s) { skipped++; continue; }
    const res = await PF.verifyRound(st.game, r, s);
    if (res.ok) ok++; else { bad++; out.append(el("p", { class: "bad" }, `nonce ${r.nonce}: ${res.problems.join("; ")}`)); }
  }
  out.prepend(el("p", { class: bad ? "bad" : "ok" },
    `Đã xác minh ${ok} ván khớp, ${bad} ván sai lệch, ${skipped} ván chờ seed được công bố.`));
}

function rulesPanel() {
  const j = st.session.jurisdiction, s = st.settings, g = st.game;
  return el("div", {},
    el("h2", {}, `Thông tin pháp lý — ${j.name}`),
    el("table", {},
      el("tr", {}, el("th", {}, "Khu vực"), el("td", {}, `${j.code}${j.verified ? "" : " (profile chưa được xác minh)"}`)),
      el("tr", {}, el("th", {}, "Tiêu chuẩn"), el("td", {}, j.standards.join("; ") || "—")),
      el("tr", {}, el("th", {}, "Thời gian tối thiểu/vòng"), el("td", {}, s.min_round_ms ? `${s.min_round_ms} ms` : "không")),
      el("tr", {}, el("th", {}, "Tự quay"), el("td", {}, s.autoplay ? `cho phép (tối đa ${s.max_autoplay_rounds || "∞"})` : "không cho phép")),
      el("tr", {}, el("th", {}, "Turbo"), el("td", {}, s.turbo ? "cho phép" : "không cho phép")),
      el("tr", {}, el("th", {}, "Mức cược cho bạn"), el("td", {}, s.line_bets.map((b) => money(b * g.bet_multiplier)).join(", ") || "—")),
      el("tr", {}, el("th", {}, "Thắng tối đa"), el("td", {}, g.max_win_x ? `${g.max_win_x}× tổng cược` : "không giới hạn")),
      el("tr", {}, el("th", {}, "RTP"), el("td", {}, `${(g.rtp * 100).toFixed(4)}%`)),
      el("tr", {}, el("th", {}, "Game fingerprint"), el("td", { class: "mono" }, g.fingerprint))),
    el("p", {}, "PAR sheet: ", ...["xlsx", "html", "csv", "json", "md"].flatMap((f, i) => [i ? " · " : "",
      el("a", { href: `/api/par?product=${encodeURIComponent(st.session.product)}&format=${f}`, class: "ok" }, f.toUpperCase())])));
}

// ---------------------------------------------------------------- wiring
function backToLobby() {
  stopAutoplay();
  st.session = null;
  $("#game").classList.add("hidden");
  $("#lobby").classList.remove("hidden");
  banner("");
}

$("#start").addEventListener("click", start);
$("#spin").addEventListener("click", () => (st.autoplay ? stopAutoplay() : doSpin()));
$("#bet-down").addEventListener("click", () => { if (!st.busy && st.betIdx > 0) { st.betIdx--; updateMeters(); } });
$("#bet-up").addEventListener("click", () => { if (!st.busy && st.betIdx < st.settings.line_bets.length - 1) { st.betIdx++; updateMeters(); } });
$("#autoplay").addEventListener("click", startAutoplay);
$("#back").addEventListener("click", backToLobby);
$("#deposit").addEventListener("click", async () => {
  try {
    const r = await api("POST", "/api/demo/deposit", { session_id: st.session.session_id, amount: 10000 });
    updateMeters(r.balance, null);
  } catch (e) { toast(e.message); }
});
$("#panel-close").addEventListener("click", closePanel);
$("#panel").addEventListener("click", (e) => { if (e.target.id === "panel") closePanel(); });
document.querySelectorAll(".tabs [data-panel]").forEach((b) => b.addEventListener("click", async () => {
  try {
    const p = b.dataset.panel;
    openPanel(p === "paytable" ? paytablePanel() : p === "history" ? await historyPanel() : p === "fair" ? await fairPanel() : rulesPanel());
  } catch (e) { toast(e.message); }
}));
document.addEventListener("keydown", (e) => {
  if (e.code === "Space" && !$("#game").classList.contains("hidden") && $("#panel").classList.contains("hidden")
      && document.activeElement.tagName !== "INPUT") {
    e.preventDefault();
    doSpin();
  }
  if (e.key === "Escape") closePanel();
});

loadLobby().catch((e) => { $("#lobby-error").textContent = `Không kết nối được server: ${e.message}`; });
