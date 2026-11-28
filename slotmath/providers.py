"""Publisher / provider profiles and mechanic gating.

A provider decides *how* rounds are produced and delivered:

* ``live``        - the game server draws outcomes at play time (own RGS, aggregators).
* ``precomputed`` - outcomes are simulated in advance and shipped as books + a weighted
                    lookup table (Stake Engine). The RGS only picks a book.

``detect_mechanics`` lists which catalogue mechanics a game uses (numbers follow the
studio catalogue, references/game-mechanics.md §14.0). ``check_provider`` returns
findings for the chosen provider. Statistical requirements of a precomputed provider
are checked on the exported files (``stake.validate_export``).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .jurisdiction import Finding

ROOT = Path(__file__).resolve().parent.parent
PROVIDER_DIR = ROOT / "providers"


@dataclass(frozen=True)
class Provider:
    code: str
    name: str
    model: str                                  # live | precomputed
    stateless: bool = False
    forbidden_features: tuple[str, ...] = ()
    trademark_terms: tuple[str, ...] = ()
    require_wincap: bool = False
    require_bounded_retrigger: bool = False
    rtp_min: float | None = None
    rtp_max: float | None = None
    mode_rtp_spread: float | None = None
    max_win_min_probability: float | None = None
    sims_min: int | None = None
    sims_max: int | None = None
    hit_rate_max_one_in: float | None = None
    payout_scale: int = 100
    money_scale: int = 1
    notes: str = ""
    docs: str = ""
    verified: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Provider":
        known = {f for f in cls.__dataclass_fields__ if f != "extra"}
        kw = {k: (tuple(v) if isinstance(v, list) else v) for k, v in d.items() if k in known}
        return cls(**kw, extra={k: v for k, v in d.items() if k not in known})


def load_provider(code_or_path: str) -> Provider:
    p = Path(code_or_path)
    if not p.suffix:
        p = PROVIDER_DIR / f"{code_or_path}.json"
    return Provider.from_dict(json.loads(p.read_text(encoding="utf-8")))


def list_providers() -> list[Provider]:
    return [load_provider(str(p)) for p in sorted(PROVIDER_DIR.glob("*.json"))]


# ------------------------------------------------------------ mechanics
@dataclass(frozen=True)
class Mechanic:
    number: int        # catalogue number (§14.0 master table)
    name: str
    detail: str
    stateful_bonus: bool = False   # state carried inside the bonus only (allowed when stateless)


def detect_mechanics(cfg) -> list[Mechanic]:
    """Catalogue mechanics present in a game config (line or grid)."""
    out: list[Mechanic] = []
    add = lambda n, name, detail="", sb=False: out.append(Mechanic(n, name, detail, sb))  # noqa: E731
    kind = getattr(cfg, "kind", "lines")
    if kind == "lines":
        add(4, "Paylines", f"{cfg.n_lines} lines on {cfg.n_reels}x{cfg.rows}")
        add(51, "Left-to-Right Pays")
        add(60, "Multi-line Wins")
        add(62, "Highest Win Only", "per line")
    else:
        pt = cfg.pay_type
        if pt == "cluster":
            add(2, "Cluster Pays", f"min {cfg.min_size}, {cfg.adjacency}-way, {cfg.cols}x{cfg.rows}")
        elif pt == "anywhere":
            add(57, "Scatter Pays (pay anywhere)", f"min {cfg.min_size}")
        elif pt == "ways":
            add(5, "All Ways", f"{cfg.rows ** cfg.cols:,} ways on {cfg.cols}x{cfg.rows}")
            add(51, "Left-to-Right Pays")
        else:
            add(4, "Paylines", f"{len(cfg.paylines)} lines")
            add(51, "Left-to-Right Pays")
            add(62, "Highest Win Only", "per line")
        if cfg.cascade:
            add(3, "Cascading / Tumbling Reels")
            mults = set(cfg.cascade_multipliers) | set(cfg.free_cascade_multipliers or ())
            if any(m > 1 for m in mults):
                add(21, "Progressive Multiplier",
                    "per cascade step" + ("; persists across free spins of the bonus" if cfg.persistent_multiplier else ""),
                    sb=cfg.persistent_multiplier)
    if getattr(cfg, "wild", None):
        add(9, "Wild", "substitutes / joins clusters")
    if getattr(cfg, "scatter", None) and getattr(cfg, "scatter_pays", None):
        add(57, "Scatter Pays", "scatter x bet")
    fs = getattr(cfg, "free_spins", None)
    if fs:
        add(7, "Free Spins", f"awards {dict(sorted(fs.awards.items()))}")
        if fs.multiplier > 1:
            add(77, "Bonus Multiplication", f"x{fs.multiplier} on free spin wins")
        if fs.retrigger:
            cap = getattr(cfg, "max_free_spins", None)
            add(75, "Bonus Retrigger", f"capped at {cap} spins" if cap else "uncapped (engine safety stop only)")
    if getattr(cfg, "max_win_x", None):
        add(64, "Win Cap", f"{cfg.max_win_x:,}x")
    return out


def check_provider(cfg, provider: Provider, product: Any = None) -> list[Finding]:
    out: list[Finding] = []
    add = lambda rule, status, detail: out.append(Finding(rule, status, detail))  # noqa: E731
    mechs = detect_mechanics(cfg)
    add("mechanics", "PASS", ", ".join(f"#{m.number} {m.name}" for m in mechs))

    if provider.require_wincap:
        ok = getattr(cfg, "max_win_x", None) is not None
        add("win cap (#64)", "PASS" if ok else "FAIL",
            f"{cfg.max_win_x:,}x" if ok else f"{provider.name} requires a max win per round (max_win_x)")
    fs = getattr(cfg, "free_spins", None)
    if provider.require_bounded_retrigger and fs and fs.retrigger:
        cap = getattr(cfg, "max_free_spins", None)
        add("bounded retrigger (#75)", "PASS" if cap else "WARN",
            f"max {cap} free spins per round" if cap else
            "retriggers are only bounded by E[retriggers] < 1 and the engine safety stop; set free_spins.max_spins")
    name = cfg.name.lower()
    hits = [t for t in provider.trademark_terms if t in name]
    if hits:
        add("trademarks", "FAIL", f"name uses trademarked term(s) {hits}; use a themed name")
    if provider.stateless:
        for m in mechs:
            if m.stateful_bonus:
                add(f"stateless (#{m.number})", "PASS", f"{m.name}: state lives inside the bonus round only, resets at round end")
        if product is not None and getattr(product, "rng", "system") == "provably_fair":
            add("rng mode", "WARN", "precomputed books are picked by the provider's RGS; provably-fair seeds do not apply")
    if provider.model == "precomputed":
        payout_ok = provider.payout_scale % cfg.n_lines == 0  # then credits x scale / n is always an integer
        add("payout units", "PASS" if payout_ok else "WARN",
            f"payoutMultiplier = credits x {provider.payout_scale} / {cfg.n_lines}"
            + ("" if payout_ok else ": not always an integer; export checks every outcome"))
    if not provider.verified:
        add("provider profile verified", "WARN", "values summarised from public docs; confirm before submission")
    return out
