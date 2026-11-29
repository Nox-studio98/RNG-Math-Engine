// Provably-fair verification in the browser (WebCrypto).
// Mirrors slotmath/rng.py exactly: HMAC-SHA256(server_seed, `${client}:${nonce}:${block}`),
// big-endian uint32 words, rejection sampling into [0, n).
"use strict";

const PF = (() => {
  const U32 = 2 ** 32;
  const hexToBytes = (hex) => new Uint8Array(hex.match(/../g).map((h) => parseInt(h, 16)));
  const bytesToHex = (b) => Array.from(new Uint8Array(b), (x) => x.toString(16).padStart(2, "0")).join("");

  async function sha256Hex(bytes) {
    return bytesToHex(await crypto.subtle.digest("SHA-256", bytes));
  }

  async function stream(serverSeedHex, clientSeed, nonce) {
    const key = await crypto.subtle.importKey("raw", hexToBytes(serverSeedHex), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
    const enc = new TextEncoder();
    let block = 0, buf = null, pos = 32;
    async function nextU32() {
      if (pos + 4 > 32) {
        buf = new DataView(await crypto.subtle.sign("HMAC", key, enc.encode(`${clientSeed}:${nonce}:${block}`)));
        block += 1; pos = 0;
      }
      const w = buf.getUint32(pos, false);
      pos += 4;
      return w;
    }
    return {
      async randbelow(n) {
        const limit = U32 - (U32 % n);
        for (;;) {
          const x = await nextU32();
          if (x < limit) return x % n;
        }
      },
    };
  }

  // Re-derive every reel stop of a recorded round and check the recorded windows/feature flow.
  async function verifyRound(game, round, revealed) {
    const problems = [];
    if ((await sha256Hex(hexToBytes(revealed.server_seed))) !== revealed.commitment) {
      return { ok: false, problems: ["server seed does not match its commitment"] };
    }
    const rng = await stream(revealed.server_seed, revealed.client_seed, round.nonce);
    const spins = [round.base, ...round.free_spins];
    if (round.kind === "engine") {
      // slotengine: one RNG stream for the whole round; every draw is recorded with its range
      const d = round.base.draws, n = round.base.ranges;
      for (let i = 0; i < d.length; i++) {
        const x = await rng.randbelow(n[i]);
        if (x !== d[i]) { problems.push(`draw ${i} is ${d[i]}, RNG gives ${x}`); break; }
      }
      return { ok: problems.length === 0, problems };
    }
    if (round.kind === "grid") {
      // grid games: every RNG draw (stops, weighted symbols, multiplier values) is recorded with its range
      for (let k = 0; k < spins.length; k++) {
        const s = spins[k];
        for (let i = 0; i < s.draws.length; i++) {
          const x = await rng.randbelow(s.ranges[i]);
          if (x !== s.draws[i]) { problems.push(`spin ${k}: draw ${i} is ${s.draws[i]}, RNG gives ${x}`); break; }
        }
        if (game.fill === "reels") {
          const strips = k > 0 && game.free_strips ? game.free_strips : game.strips;
          for (let c = 0; c < game.cols; c++) for (let r = 0; r < game.rows; r++) {
            if (s.window[r][c] !== strips[c][(s.stops[c] + r) % strips[c].length]) problems.push(`spin ${k}: board mismatch at row ${r}, col ${c + 1}`);
          }
        }
      }
      return { ok: problems.length === 0, problems };
    }
    for (let k = 0; k < spins.length; k++) {
      const stops = [];
      const lengths = (k > 0 && game.free_strips ? game.free_strips : game.strips).map((x) => x.length);
      for (const n of lengths) stops.push(await rng.randbelow(n));
      const rec = spins[k].stops;
      if (stops.join(",") !== rec.join(",")) problems.push(`spin ${k}: stops ${rec} != RNG ${stops}`);
      // window must be the strip symbols at those stops
      const strips = k > 0 && game.free_strips ? game.free_strips : game.strips;
      for (let i = 0; i < game.reels; i++) {
        const strip = strips[i];
        for (let r = 0; r < game.rows; r++) {
          if (spins[k].window[r][i] !== strip[(stops[i] + r) % strip.length]) {
            problems.push(`spin ${k}: window mismatch at row ${r}, reel ${i + 1}`);
          }
        }
      }
    }
    // free-spin count must follow the award table (unless the max win ended the round)
    if (game.free_spins) {
      const award = (c) => game.free_spins.awards[String(c)] || 0;
      let expected = award(round.base.scatter.count);
      for (const f of round.free_spins) if (game.free_spins.retrigger) expected += award(f.scatter.count);
      if (round.free_spins.length !== expected && !round.max_win_reached) {
        problems.push(`free spins played ${round.free_spins.length}, award table gives ${expected}`);
      }
    }
    return { ok: problems.length === 0, problems };
  }

  return { verifyRound, sha256Hex, stream };
})();
