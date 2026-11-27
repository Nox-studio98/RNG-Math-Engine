// Lucky Fruits — a custom frontend built on the SlotMath SDK.
// Everything about the game (strips, lines, pays, RTP) and every rule (bets, min round
// duration, LDW, net position) comes from the server; this file only draws.
"use strict";

const FRUIT = {
  W: { t: "W", c: "#7b2ff7" }, SV: { t: "7", c: "#d7263d" }, BE: { t: "🔔", c: "#f29e00" },
  PL: { t: "P", c: "#6a2c91" }, OR: { t: "O", c: "#ff7f11" }, LE: { t: "L", c: "#c9b400" }, CH: { t: "C", c: "#c1121f" },
};
const look = (s) => FRUIT[s] || { t: s, c: "#555" };
const $ = (s) => document.querySelector(s);
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
let game, busy = false;

function symEl(code) {
  const d = document.createElement("div");
  d.className = "sym";
  const i = document.createElement("i");
  i.textContent = look(code).t;
  i.style.background = look(code).c;
  d.append(i);
  return d;
}

function draw(window) {
  const box = $("#reels");
  box.innerHTML = "";
  for (let i = 0; i < game.game.reels; i++) {
    const reel = document.createElement("div");
    reel.className = "reel";
    const col = document.createElement("div");
    col.className = "col";
    for (let r = 0; r < game.game.rows; r++) col.append(symEl(window[r][i]));
    reel.append(col);
    box.append(reel);
  }
}

async function roll(window) {
  const reels = [...document.querySelectorAll(".reel")];
  await Promise.all(reels.map((reel, i) => {
    const strip = game.game.strips[i];
    const col = document.createElement("div");
    col.className = "col";
    for (let r = 0; r < game.game.rows; r++) col.append(symEl(window[r][i]));
    const extra = 10 + i * 4;
    for (let k = 0; k < extra; k++) col.append(symEl(strip[(k * 7 + i) % strip.length]));
    const h = reel.clientHeight / game.game.rows;
    col.style.transform = `translateY(${-extra * h}px)`;
    reel.replaceChildren(col);
    return new Promise((done) => {
      requestAnimationFrame(() => requestAnimationFrame(() => {
        col.style.transition = `transform ${700 + i * 250}ms cubic-bezier(.3,.8,.3,1.1)`;
        col.style.transform = "translateY(0)";
      }));
      setTimeout(done, 750 + i * 250);
    });
  }));
}

function highlight(spin) {
  for (const w of spin.line_wins) {
    for (const [r, i] of w.positions) document.querySelectorAll(".reel")[i].querySelectorAll(".sym")[r].classList.add("hit");
  }
}

function money(m) { return game.formatMoney(m); }

function refreshMeta() {
  $("#balance").textContent = money(game.balance);
  const s = game.stats, parts = [];
  if (game.settings.display_session_time) {
    // server clock at last refresh + local time elapsed since then
    const secs = Math.floor(s.now - s.started + (Date.now() / 1000 - game._statsAt));
    parts.push(`Phiên: ${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")}`);
  }
  if (game.settings.display_net_position) parts.push(`Lãi/lỗ: ${money(s.net_position)}`);
  if (game.settings.display_rtp) parts.push(`RTP ${(game.game.rtp * 100).toFixed(2)}%`);
  $("#meta").textContent = parts.join(" · ");
}

async function present(round) {
  $("#msg").textContent = "";
  await roll(round.base.window);
  highlight(round.base);
  $("#win").textContent = money(round.win);
  if (game.shouldCelebrate(round)) $("#msg").textContent = `THẮNG ${money(round.win)}!`;
  else if (round.win > 0) $("#msg").textContent = `${money(round.win)}`;   // no celebration (LDW rule)
}

async function spin() {
  if (busy) return;
  const lineBet = Number($("#bet").value);
  if (game.balance < game.totalBet(lineBet)) { $("#msg").textContent = "Số dư không đủ"; return; }
  busy = true;
  $("#spin").disabled = true;
  try {
    const round = await game.spin(lineBet);
    $("#balance").textContent = money(game.balance - round.win);
    await present(round);
    await game.finish(round);     // waits the jurisdiction's min round duration, then acks
  } catch (e) {
    $("#msg").textContent = e.code === "min_round_duration" ? "Chờ một chút…" : e.message;
  }
  busy = false;
  $("#spin").disabled = false;
}

function paytable() {
  const g = game.game, rows = Object.entries(g.paytable).map(([s, p]) =>
    `<tr><td><b style="color:${look(s).c}">${look(s).t}</b> ${s}</td>${Object.entries(p).map(([k, v]) => `<td>${k}× = ${v}× line</td>`).join("")}</tr>`);
  $("#paytable").innerHTML = `<p>${g.paylines.length} line, trả từ trái sang phải. W thay mọi symbol.` +
    `${g.max_win_x ? ` Thắng tối đa ${g.max_win_x}× tổng cược.` : ""}</p><table>${rows.join("")}</table>`;
}

async function main() {
  game = await SlotMath.connect({ playerId: new URLSearchParams(location.search).get("player") || "fruit-fan" });
  game._statsAt = Date.now() / 1000;
  $("#juris").textContent = game.jurisdiction.code;
  $("#juris").title = game.jurisdiction.name;
  $("#bet").innerHTML = game.lineBets.map((b) => `<option value="${b}">${money(game.totalBet(b))}</option>`).join("");
  $("#bet").value = game.settings.default_line_bet;
  draw(game.game.strips[0].slice(0, game.game.rows).map((_, r) => game.game.strips.map((s) => s[r])));
  paytable();
  refreshMeta();
  game.onChange(() => { game._statsAt = Date.now() / 1000; refreshMeta(); });
  setInterval(refreshMeta, 1000);
  if (game.provablyFair) {
    $("#fair").classList.remove("hidden");
    const info = () => { $("#pf-info").textContent = `commitment ${game.provablyFair.commitment} · client ${game.provablyFair.client_seed} · nonce ${game.provablyFair.next_nonce}`; };
    info();
    game.onChange(info);
    $("#rotate").onclick = async () => {
      await game.rotateSeed();
      const v = await game.verifyAll();
      $("#pf-result").textContent = `Khớp ${v.ok}, sai ${v.bad}, chờ công bố ${v.pending}`;
    };
  }
  if (game.unfinishedRound) {        // recovery: replay the round the player did not see finish
    $("#msg").textContent = "Khôi phục ván trước…";
    await wait(500);
    await present(game.unfinishedRound);
    await game.finish(game.unfinishedRound);
  }
  $("#spin").disabled = false;
  $("#spin").onclick = spin;
}

main().catch((e) => { $("#msg").textContent = `Lỗi kết nối: ${e.message}`; });
