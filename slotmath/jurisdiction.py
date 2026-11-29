"""Jurisdiction profiles, product (deployment) settings and compliance checks.

* A **jurisdiction profile** (``jurisdictions/*.json``) holds market rules:
  min RTP, max win cap, max stake, min round duration, autoplay/turbo bans,
  display duties.
* A **product** (``products/*.json``) is one game deployed in one jurisdiction:
  game math file + bet levels + RNG mode + UI options.
* ``check_compliance`` compares the product and its exact math with the
  profile. The game server refuses to start a product with any FAIL.

The bundled profile values are a starting point: ``verified: false`` means
they must be confirmed against current regulation and with the testing lab.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .games import AnyGame, compute_math, load_game

ROOT = Path(__file__).resolve().parent.parent
JURISDICTION_DIR = ROOT / "jurisdictions"


@dataclass(frozen=True)
class Jurisdiction:
    code: str
    name: str
    currency: str = "EUR"
    min_rtp: float | None = None
    max_win_x: int | None = None
    max_stake: int | None = None                    # per round, minor currency units
    max_stake_by_age: tuple[tuple[int, int], ...] = ()  # (max_age, max_stake)
    min_round_ms: int | None = None
    autoplay: bool = True
    turbo: bool = True
    slam_stop: bool = True
    feature_buy: bool = True
    display_net_position: bool = False
    display_session_time: bool = False
    no_ldw_celebration: bool = False
    display_rtp: bool = True
    reality_check_minutes: int | None = None
    standards: tuple[str, ...] = ()
    notes: str = ""
    verified: bool = False

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Jurisdiction":
        return cls(
            code=d["code"],
            name=d.get("name", d["code"]),
            currency=d.get("currency", "EUR"),
            min_rtp=d.get("min_rtp"),
            max_win_x=d.get("max_win_x"),
            max_stake=d.get("max_stake"),
            max_stake_by_age=tuple(sorted((int(b["max_age"]), int(b["max_stake"])) for b in d.get("max_stake_by_age", []))),
            min_round_ms=d.get("min_round_ms"),
            autoplay=bool(d.get("autoplay", True)),
            turbo=bool(d.get("turbo", True)),
            slam_stop=bool(d.get("slam_stop", True)),
            feature_buy=bool(d.get("feature_buy", True)),
            display_net_position=bool(d.get("display_net_position", False)),
            display_session_time=bool(d.get("display_session_time", False)),
            no_ldw_celebration=bool(d.get("no_ldw_celebration", False)),
            display_rtp=bool(d.get("display_rtp", True)),
            reality_check_minutes=d.get("reality_check_minutes"),
            standards=tuple(d.get("standards", [])),
            notes=d.get("notes", ""),
            verified=bool(d.get("verified", False)),
        )

    def max_stake_for_age(self, age: int | None) -> int | None:
        """Per-round stake limit for a player of this age (None = no limit)."""
        if age is not None:
            for max_age, stake in self.max_stake_by_age:
                if age <= max_age:
                    return stake if self.max_stake is None else min(stake, self.max_stake)
        return self.max_stake


def load_jurisdiction(code_or_path: str) -> Jurisdiction:
    p = Path(code_or_path)
    if not p.suffix:
        p = JURISDICTION_DIR / f"{code_or_path}.json"
    with open(p, encoding="utf-8") as fh:
        return Jurisdiction.from_dict(json.load(fh))


def list_jurisdictions() -> list[Jurisdiction]:
    return [load_jurisdiction(str(p)) for p in sorted(JURISDICTION_DIR.glob("*.json"))]


@dataclass
class Product:
    id: str
    game_path: Path
    jurisdiction: Jurisdiction
    line_bets: tuple[int, ...]
    default_line_bet: int
    currency: str
    rng: str = "system"                    # "system" | "provably_fair"
    autoplay: bool = False
    turbo: bool = False
    min_round_ms: int = 0
    max_autoplay_rounds: int | None = None
    frontend_path: Path | None = None      # custom frontend build (None = built-in UI)
    provider: str = "own_rgs"              # publisher / RGS profile (providers/*.json)
    credit_unit: int = 1                   # credits per minor money unit (engine games with fine bet_credits)
    game: AnyGame = field(init=False)

    def __post_init__(self) -> None:
        self.game = load_game(self.game_path)

    @classmethod
    def load(cls, path: str | Path) -> "Product":
        path = Path(path)
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
        juris = load_jurisdiction(d["jurisdiction"])
        return cls(
            id=d.get("id", path.stem),
            game_path=(path.parent / d["game"]).resolve(),
            jurisdiction=juris,
            line_bets=tuple(int(b) for b in d["line_bets"]),
            default_line_bet=int(d.get("default_line_bet", d["line_bets"][0])),
            currency=d.get("currency", juris.currency),
            rng=d.get("rng", "system"),
            autoplay=bool(d.get("autoplay", False)),
            turbo=bool(d.get("turbo", False)),
            min_round_ms=int(d.get("min_round_ms") or 0),
            max_autoplay_rounds=d.get("max_autoplay_rounds"),
            frontend_path=(path.parent / d["frontend"]).resolve() if d.get("frontend") else None,
            provider=d.get("provider", "own_rgs"),
            credit_unit=int(d.get("credit_unit", 1)),
        )

    # ---- effective runtime settings: the stricter of product and jurisdiction
    @property
    def autoplay_allowed(self) -> bool:
        return self.autoplay and self.jurisdiction.autoplay

    @property
    def turbo_allowed(self) -> bool:
        return self.turbo and self.jurisdiction.turbo

    @property
    def effective_min_round_ms(self) -> int:
        return max(self.min_round_ms, self.jurisdiction.min_round_ms or 0)

    def total_bet(self, line_bet: int) -> int:
        return line_bet * self.game.n_lines // self.credit_unit

    def money(self, credits: int, line_bet: int) -> int:
        """Win in minor units; with credit_unit > 1 fractions of a minor unit are rounded down."""
        return credits * line_bet // self.credit_unit

    def allowed_line_bets(self, age: int | None = None) -> tuple[int, ...]:
        limit = self.jurisdiction.max_stake_for_age(age)
        return tuple(b for b in self.line_bets if limit is None or self.total_bet(b) <= limit)


@dataclass(frozen=True)
class Finding:
    rule: str
    status: str   # PASS | FAIL | WARN
    detail: str


def check_compliance(product: Product, gm=None) -> list[Finding]:
    j, cfg = product.jurisdiction, product.game
    gm = gm or compute_math(cfg)
    out: list[Finding] = []

    def add(rule: str, ok: bool, detail: str, warn: bool = False) -> None:
        out.append(Finding(rule, "PASS" if ok else ("WARN" if warn else "FAIL"), detail))

    rtp = gm.rtp_paid
    simulated = hasattr(gm, "half_width")
    how = f" (simulated, 99% CI ±{gm.half_width():.4%}, {gm.rounds:,} rounds)" if simulated else ""
    if j.min_rtp is not None:
        add("min RTP", rtp >= j.min_rtp, f"RTP {rtp:.4%}{how} vs minimum {j.min_rtp:.2%}")
        if simulated and rtp >= j.min_rtp and gm.ci()[0] < j.min_rtp:
            out.append(Finding("min RTP margin", "WARN", "lower CI bound is below the minimum: run more rounds"))
    else:
        add("min RTP", True, f"RTP {rtp:.4%}{how}; no minimum in profile")

    if j.max_win_x is not None:
        ok = cfg.max_win_x is not None and cfg.max_win_x <= j.max_win_x
        add("max win cap", ok, f"game cap {cfg.max_win_x}x vs required <= {j.max_win_x}x")
    else:
        add("max win cap", True, f"game cap {cfg.max_win_x or 'none'}; no cap required")

    top = max(product.total_bet(b) for b in product.line_bets)
    if j.max_stake is not None:
        add("max stake", top <= j.max_stake, f"highest total bet {top} vs limit {j.max_stake} ({product.currency} minor units)")
    for max_age, stake in j.max_stake_by_age:
        n = len(product.allowed_line_bets(max_age))
        add(f"stake limit age <= {max_age}", n > 0,
            f"{n} bet level(s) <= {stake} available; higher levels are blocked at runtime for these players")

    if j.min_round_ms:
        add("min round duration", product.effective_min_round_ms >= j.min_round_ms,
            f"enforced {product.effective_min_round_ms} ms (server + client) vs required {j.min_round_ms} ms")
    for flag in ("autoplay", "turbo"):
        wanted = getattr(product, flag)
        allowed = getattr(j, flag)
        add(flag, allowed or not wanted, f"product {'on' if wanted else 'off'}, jurisdiction {'allows' if allowed else 'bans'}")
    if not j.feature_buy:
        add("feature buy", True, "game has no feature buy")

    add("bet levels", all(b > 0 for b in product.line_bets) and product.default_line_bet in product.line_bets
        and all(b * cfg.n_lines % product.credit_unit == 0 for b in product.line_bets),
        f"line bets {list(product.line_bets)}, default {product.default_line_bet}"
        + (f", {product.credit_unit} credits per minor unit (wins rounded down to the minor unit)" if product.credit_unit > 1 else ""))
    add("currency", product.currency == j.currency, f"product {product.currency}, jurisdiction {j.currency}", warn=True)
    add("rng mode", product.rng in ("system", "provably_fair"), f"{product.rng}")
    add("profile verified", j.verified, "profile values must be confirmed with regulator / lab" if not j.verified else "verified", warn=True)
    for wmsg in cfg.warnings():
        out.append(Finding("game design", "WARN", wmsg))
    from .providers import check_provider, load_provider

    prov = load_provider(product.provider)
    for f in check_provider(cfg, prov, product):
        if f.rule == "mechanics":
            continue
        out.append(Finding(f"{prov.code}: {f.rule}", f.status, f.detail))
    if prov.model == "precomputed":
        out.append(Finding(f"{prov.code}: delivery", "WARN",
                           "precomputed provider: ship with `slotmath stake-export`; this server only emulates it locally"))
    return out


def compliance_ok(findings: list[Finding]) -> bool:
    return all(f.status != "FAIL" for f in findings)
