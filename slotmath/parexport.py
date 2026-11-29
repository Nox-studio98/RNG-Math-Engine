"""PAR sheet export: one data model for every game type, written as xlsx, csv, json, html or md.

    data = build_par(cfg, stats)          # sections of tables
    write_par(data, "PAR.xlsx")           # format from the extension (or fmt=...)

Sections (each a table with columns and rows):
  Summary, RTP (by component / bet mode), Win distribution, Paytable, Symbol contributions
  (exact line games), Scatter / features, Reels or weights, Paylines, Mechanics.

Line games use the exact full-cycle math (fractions shown as decimals and as exact values);
grid and slotengine games use Monte Carlo statistics with 99% confidence intervals.
"""

from __future__ import annotations

import csv
import html
import io
import json
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any


@dataclass
class Table:
    title: str
    columns: list[str]
    rows: list[list[Any]] = field(default_factory=list)
    note: str = ""


@dataclass
class ParData:
    game: str
    kind: str
    fingerprint: str
    method: str
    tables: list[Table] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"game": self.game, "kind": self.kind, "fingerprint": self.fingerprint, "method": self.method,
                "tables": [{"title": t.title, "columns": t.columns, "rows": t.rows, "note": t.note} for t in self.tables]}


def _num(x):
    if isinstance(x, Fraction):
        return float(x)
    return x


def _odds(p) -> str:
    p = float(p)
    return "never" if p <= 0 else f"1 in {1 / p:,.2f}"


# ---------------------------------------------------------------- builders
def build_par(cfg, stats=None, mode_stats: dict | None = None) -> ParData:
    kind = getattr(cfg, "kind", "lines")
    if kind == "engine":
        return _engine(cfg, mode_stats or ({"base": stats} if stats else None))
    if kind == "grid":
        return _grid(cfg, stats)
    return _lines(cfg, stats)


def _summary(rows) -> Table:
    return Table("Summary", ["Item", "Value"], [[k, _num(v)] for k, v in rows])


def _lines(cfg, gm) -> ParData:
    from .analysis import analytic, scatter_distribution
    from .gamemath import GameMath, analytic_rtp

    gm = gm or GameMath.compute(cfg)
    an = analytic(cfg)
    check = analytic_rtp(cfg) == gm.rtp
    d = ParData(cfg.name, "lines", cfg.fingerprint(),
                "Exact: full-cycle enumeration of every stop combination, cross-checked by an independent "
                "analytic (symbol-count) computation" + (" (MATCH)" if check else " (MISMATCH: do not submit)"))
    rows = [("Game", cfg.name), ("Fingerprint (SHA-256)", cfg.fingerprint()),
            ("Layout", f"{cfg.n_reels} reels x {cfg.rows} rows, {cfg.n_lines} paylines"),
            ("Cycle (stop combinations)", cfg.cycle), ("RTP", float(gm.rtp)), ("RTP exact", str(gm.rtp)),
            ("Analytic cross-check", "MATCH" if check else "MISMATCH")]
    if gm.capped:
        rows += [("Max win cap (x bet)", cfg.max_win_x), ("RTP after cap", gm.rtp_paid)]
    rows += [("Hit frequency", gm.hit_frequency), ("Standard deviation", gm.std_paid),
             ("Volatility index (95%)", gm.volatility_index()),
             ("Max single base spin win (x bet)", gm.base.max_win),
             ("Rounds for ±0.1% RTP at 99%", gm.spins_for_precision(0.001))]
    if cfg.free_spins:
        rows += [("Feature trigger", _odds(gm.trigger_probability)),
                 ("Avg free spins per trigger", gm.expected_free_spins_per_trigger),
                 ("Avg feature win per trigger (x bet)", gm.expected_feature_win)]
    d.tables.append(_summary(rows))
    rtp = Table("RTP", ["Component", "RTP", "Exact"], [["Base game", float(gm.rtp_base), str(gm.rtp_base)]])
    if cfg.free_spins:
        rtp.rows.append(["Free-spin feature", float(gm.rtp_feature), str(gm.rtp_feature)])
    rtp.rows.append(["Total", float(gm.rtp), str(gm.rtp)])
    if gm.capped:
        rtp.rows.append(["Total after cap", gm.rtp_paid, "numerical (FFT)"])
    d.tables.append(rtp)
    d.tables.append(Table("Win distribution", ["Win band (x bet)", "Probability", "Odds", "RTP contribution"],
                          [[lb, float(p), _odds(p), float(r)] for lb, p, r in gm.base.bands()],
                          "single base spin, excluding feature continuation"))
    contrib = Table("Symbol contributions", ["Symbol", "Count", "Pay (x line bet)", "Combos per line", "Probability per line",
                                             "Odds", "RTP contribution"])
    for (sym, cnt), (n, pay) in sorted(an.contributions.items(), key=lambda kv: (-kv[1][1], kv[0])):
        p = Fraction(n, an.cycle)
        contrib.rows.append([sym, cnt, pay, n, float(p), _odds(p), float(p * pay)])
    d.tables.append(contrib)
    _paytable_lines(d, cfg)
    if cfg.scatter:
        t = Table("Scatter", ["Scatters", "Combos", "Probability", "Pay (x total bet)", "Free spins"])
        for k, n in sorted(scatter_distribution(cfg).items()):
            t.rows.append([k, n, n / cfg.cycle, cfg.scatter_pays.get(k, 0), cfg.free_spins.award(k) if cfg.free_spins else 0])
        d.tables.append(t)
    _reels(d, cfg.reels, "Reels")
    if cfg.free_spins and cfg.free_spins.reels:
        _reels(d, cfg.free_spins.reels, "Free-spin reels")
    d.tables.append(Table("Paylines", ["Line"] + [f"Reel {i + 1}" for i in range(cfg.n_reels)],
                          [[j + 1, *l] for j, l in enumerate(cfg.paylines)], "row index per reel, 0 = top"))
    return d


def _paytable_lines(d: ParData, cfg) -> None:
    t = Table("Paytable", ["Symbol"] + [f"{k} of a kind" for k in range(1, cfg.n_reels + 1)], [], "x line bet")
    for s, pays in cfg.paytable.items():
        t.rows.append([s] + [pays.get(k, "") for k in range(1, cfg.n_reels + 1)])
    d.tables.append(t)


def _reels(d: ParData, reels, title: str) -> None:
    syms = sorted({s for r in reels for s in r})
    counts = [Counter(r) for r in reels]
    t = Table(f"{title}: symbol counts", ["Symbol"] + [f"Reel {i + 1}" for i in range(len(reels))])
    for s in syms:
        t.rows.append([s] + [c.get(s, 0) for c in counts])
    t.rows.append(["Total"] + [len(r) for r in reels])
    d.tables.append(t)
    n = max(len(r) for r in reels)
    d.tables.append(Table(f"{title}: strips", ["Stop"] + [f"Reel {i + 1}" for i in range(len(reels))],
                          [[i] + [r[i] if i < len(r) else "" for r in reels] for i in range(n)]))


def _sim_rows(st) -> list[tuple[str, Any]]:
    lo, hi = st.ci()
    return [("RTP", st.rtp), ("RTP 99% CI low", lo), ("RTP 99% CI high", hi), ("Rounds simulated", st.rounds),
            ("Hit frequency", st.hit_frequency), ("Standard deviation", st.std_paid),
            ("Volatility index (95%)", st.volatility_index()), ("Rounds for ±0.1% RTP at 99%", st.spins_for_precision(0.001))]


def _bands(st, wager, bet) -> Table:
    from .gridmath import BAND_EDGES

    edges = BAND_EDGES
    t = Table("Win distribution", ["Win band (x bet)", "Probability", "Odds", "RTP contribution"])
    labels = {"-1": "no win"}
    for i, e in enumerate(edges):
        hi_ = edges[i + 1] if i + 1 < len(edges) else None
        labels[str(i)] = f"(0, {hi_})" if e == 0 else (f"[{e}, {hi_})" if hi_ else f">= {e}")
    for k in ["-1"] + [str(i) for i in range(len(edges))]:
        n = st.band_n.get(k, 0)
        if n:
            t.rows.append([labels[k], n / st.rounds, _odds(n / st.rounds), st.band_sum.get(k, 0) / wager])
    return t


def _grid(cfg, m) -> ParData:
    from .gridmath import grid_math

    m = m or grid_math(cfg)
    exact = not hasattr(m, "half_width")
    d = ParData(cfg.name, "grid", cfg.fingerprint(),
                "Exact enumeration of every stop combination including cascades" if exact else
                "Monte Carlo through the live engine (Mersenne Twister randrange), 99% confidence intervals")
    rows = [("Game", cfg.name), ("Fingerprint (SHA-256)", cfg.fingerprint()),
            ("Board", f"{cfg.cols} x {cfg.rows}"), ("Pay type", cfg.pay_type), ("Total bet (credits)", cfg.bet_credits),
            ("Cascade", cfg.cascade), ("Max win cap (x bet)", cfg.max_win_x or "none")]
    if exact:
        rows += [("RTP", float(m.rtp)), ("RTP exact", str(m.rtp)), ("RTP after cap", m.rtp_paid),
                 ("Hit frequency", float(m.hit_frequency)), ("Standard deviation", m.std_paid)]
    else:
        rows += _sim_rows(m) + [("Base game RTP", m.rtp_base), ("Feature RTP", m.rtp_feature),
                                ("Feature trigger", _odds(m.trigger_probability)),
                                ("Highest win seen (x bet)", m.max_credits / cfg.bet_credits), ("Cap hits", m.cap_hits)]
    d.tables.append(_summary(rows))
    if not exact:
        d.tables.append(_bands(m, m.rounds * cfg.bet_credits, cfg.bet_credits))
        d.tables.append(Table("Symbol contributions (base game)", ["Symbol", "RTP contribution"],
                              [[s, v / (m.rounds * cfg.bet_credits)] for s, v in sorted(m.sym_base.items(), key=lambda kv: -kv[1])]))
    tiers = sorted({k for p in cfg.paytable.values() for k in p})
    d.tables.append(Table("Paytable", ["Symbol"] + [str(k) for k in tiers],
                          [[s] + [p.get(k, "") for k in tiers] for s, p in cfg.paytable.items()], "credits; size/count tiers"))
    if cfg.fill.kind == "reels":
        _reels(d, cfg.fill.reels, "Reels")
    else:
        syms = sorted({s for col in cfg.fill.weights for s, _ in col})
        d.tables.append(Table("Weights", ["Symbol"] + [f"Col {i + 1}" for i in range(cfg.cols)],
                              [[s] + [dict(c).get(s, 0) for c in cfg.fill.weights] for s in syms]))
    if cfg.mult_symbol:
        d.tables.append(Table("Multiplier symbol values", ["Value", "Weight (base)", "Weight (free spins)"],
                              [[v, w, dict(cfg.mult_free_values or ()).get(v, "")] for v, w in cfg.mult_values]))
    return d


def _engine(cfg, mode_stats) -> ParData:
    from slotengine.catalogue import CATALOGUE

    from .games import engine_math

    mode_stats = mode_stats or {m: engine_math(cfg, mode=m) for m in cfg.modes}
    base = mode_stats.get("base") or next(iter(mode_stats.values()))
    d = ParData(cfg.name, "engine", cfg.fingerprint(),
                f"Monte Carlo through slotengine (Mersenne Twister randrange), 99% confidence intervals; "
                f"decision policy {base.policy}")
    d.tables.append(_summary([("Game", cfg.name), ("Fingerprint (SHA-256)", cfg.fingerprint()),
                              ("Board", f"{cfg.n_cols} reels x {cfg.rows} rows" + (" (variable heights)" if cfg.base.heights else "")),
                              ("Total bet (credits)", cfg.bet_credits), ("Max win cap (x bet)", cfg.max_win_x or "none")]
                             + _sim_rows(base) + [("Base game RTP", base.rtp_base), ("Feature RTP", base.rtp_feature)]))
    t = Table("RTP by bet mode", ["Mode", "Cost (x bet)", "Rounds", "RTP", "CI low", "CI high", "Hit rate", "Std dev",
                                  "Max seen (x cost)"])
    for m, st in mode_stats.items():
        lo, hi = st.ci()
        t.rows.append([m, st.cost, st.rounds, st.rtp, lo, hi, st.hit_frequency, st.std,
                       st.max_credits / (cfg.bet_credits * st.cost)])
    d.tables.append(t)
    d.tables.append(Table("Features", ["Feature", "Rounds with feature", "Frequency"],
                          [[f, n, _odds(n / base.rounds)] for f, n in sorted(base.features.items())]
                          + [[f"jackpot {k}", n, _odds(n / base.rounds)] for k, n in sorted(base.jackpots.items())]))
    d.tables.append(_bands(base, base.wager, cfg.bet_credits))
    for i, ev in enumerate(cfg.base.evaluators):
        spec = ev.spec
        if spec["type"] == "scatter":
            d.tables.append(Table(f"Scatter pays ({spec['symbol']})", ["Count", "Pay (credits)"],
                                  [[k, v] for k, v in spec["pays"].items()]))
            continue
        tiers = sorted({int(k) for p in spec["paytable"].values() for k in p})
        d.tables.append(Table(f"Paytable {i + 1}: {spec['type']}" + (f" ({spec['direction']})" if spec.get("direction") else ""),
                              ["Symbol"] + [str(k) for k in tiers],
                              [[s] + [p.get(str(k), "") for k in tiers] for s, p in spec["paytable"].items()], "credits"))
    f = cfg.base.fill
    if hasattr(f, "strips"):
        _reels(d, f.strips, "Base reels")
    else:
        syms = sorted({s for t_ in f.tables for s in t_.items})
        d.tables.append(Table("Base weights", ["Symbol"] + [f"Reel {i + 1}" for i in range(len(f.tables))],
                              [[s] + [dict(zip(t_.items, t_.weights)).get(s, 0) for t_ in f.tables] for s in syms]))
    if cfg.base.heights:
        hs = sorted({h for t_ in cfg.base.heights for h in t_.items})
        d.tables.append(Table("Reel heights (weights)", ["Rows"] + [f"Reel {i + 1}" for i in range(len(cfg.base.heights))],
                              [[h] + [dict(zip(t_.items, t_.weights)).get(h, 0) for t_ in cfg.base.heights] for h in hs]))
    names = {n: name for n, name, _, _ in CATALOGUE}
    mech = Table("Mechanics", ["Plugin", "Catalogue", "Stake Engine status"])
    for p in cfg.plugins():
        mech.rows.append([p.uid, ", ".join(f"#{n} {names.get(n, '')}" for n in p.numbers), getattr(p, "stake_status", p.stake)])
    d.tables.append(mech)
    d.tables.append(Table("Bet modes", ["Mode", "Cost", "Starts", "Award"],
                          [[m, s.get("cost", 1), s.get("start", ""), json.dumps(s.get("award", ""))] for m, s in cfg.modes.items()]))
    return d


# ----------------------------------------------------------------- writers
def _fmt(col: str, v):
    if isinstance(v, float) and any(k in col.lower() for k in ("rtp", "probability", "frequency", "hit", "ci ")) \
            and "rounds" not in col.lower():
        return f"{v:.6%}"
    if isinstance(v, float):
        return f"{v:,.6g}"
    return "" if v is None else str(v)


def _cells(t: Table, r: list) -> list[str]:
    if t.title == "Summary":   # format by the row label
        return [str(r[0]), _fmt(str(r[0]), r[1])]
    return [_fmt(c, v) for c, v in zip(t.columns, r)]


def to_markdown(d: ParData) -> str:
    out = [f"# PAR sheet — {d.game}\n", f"- Fingerprint: `{d.fingerprint}`", f"- Method: {d.method}\n"]
    for t in d.tables:
        out.append(f"## {t.title}\n")
        if t.note:
            out.append(f"_{t.note}_\n")
        out.append("| " + " | ".join(t.columns) + " |")
        out.append("|" + "---|" * len(t.columns))
        for r in t.rows:
            out.append("| " + " | ".join(_cells(t, r)) + " |")
        out.append("")
    return "\n".join(out)


def to_html(d: ParData) -> str:
    parts = [f"<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
             f"<title>PAR sheet</title><style>"
             ":root{--bg:#fff;--fg:#1d2433;--muted:#5b6478;--line:#dfe3ec;--head:#f3f5f9}"
             "@media (prefers-color-scheme:dark){:root{--bg:#11141c;--fg:#e8eaf0;--muted:#9aa3b5;--line:#2a3142;--head:#1a1f2b}}"
             "body{background:var(--bg);color:var(--fg);font:14px/1.45 system-ui,sans-serif;margin:0;padding:16px}"
             "main{max-width:1100px;margin:auto}h1{margin:0 0 4px}p.m{color:var(--muted);margin:2px 0}"
             "section{margin:22px 0}h2{font-size:17px;margin:0 0 8px}.wrap{overflow-x:auto}"
             "table{border-collapse:collapse;min-width:50%;font-variant-numeric:tabular-nums}"
             "th,td{border-bottom:1px solid var(--line);padding:5px 10px;text-align:left;white-space:nowrap}"
             "th{background:var(--head);font-weight:600}code{font-size:12px;word-break:break-all}"
             "</style></head><body><main>"]
    parts.append(f"<h1>PAR sheet — {html.escape(d.game)}</h1><p class='m'>Fingerprint <code>{d.fingerprint}</code></p>"
                 f"<p class='m'>{html.escape(d.method)}</p>")
    for t in d.tables:
        parts.append(f"<section><h2>{html.escape(t.title)}</h2>" + (f"<p class='m'>{html.escape(t.note)}</p>" if t.note else ""))
        parts.append("<div class='wrap'><table><tr>" + "".join(f"<th>{html.escape(c)}</th>" for c in t.columns) + "</tr>")
        for r in t.rows:
            parts.append("<tr>" + "".join(f"<td>{html.escape(x)}</td>" for x in _cells(t, r)) + "</tr>")
        parts.append("</table></div></section>")
    parts.append("</main></body></html>")
    return "".join(parts)


def to_csv_zip(d: ParData) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i, t in enumerate(d.tables, 1):
            s = io.StringIO()
            w = csv.writer(s)
            w.writerow(t.columns)
            w.writerows([[_num(v) for v in r] for r in t.rows])
            name = "".join(ch if ch.isalnum() else "_" for ch in t.title).strip("_")[:40]
            z.writestr(f"{i:02d}_{name}.csv", s.getvalue())
        z.writestr("meta.json", json.dumps({k: v for k, v in d.to_dict().items() if k != "tables"}, indent=2))
    return buf.getvalue()


def to_xlsx(d: ParData) -> bytes:
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook()
    head = PatternFill("solid", fgColor="1F2A44")
    bold_white = Font(bold=True, color="FFFFFF")
    first = True
    used: set[str] = set()
    for t in d.tables:
        title = "".join(ch for ch in t.title if ch not in "[]:*?/\\")[:31] or "Sheet"
        base_t, k = title, 2
        while title in used:
            title = f"{base_t[:28]}_{k}"
            k += 1
        used.add(title)
        ws = wb.active if first else wb.create_sheet()
        first = False
        ws.title = title
        r0 = 1
        if t.title == "Summary":
            ws.append([f"PAR sheet — {d.game}"])
            ws["A1"].font = Font(bold=True, size=14)
            ws.append(["Method", d.method])
            ws.append([])
            r0 = 4
        if t.note:
            ws.append([t.note])
            ws.cell(ws.max_row, 1).font = Font(italic=True, color="5B6478")
            r0 = ws.max_row + 1
        ws.append(t.columns)
        for c in range(1, len(t.columns) + 1):
            cell = ws.cell(r0, c)
            cell.fill, cell.font = head, bold_white
            cell.alignment = Alignment(horizontal="center")
        for row in t.rows:
            ws.append([_num(v) for v in row])
        for c, col in enumerate(t.columns, 1):
            pct = any(k in col.lower() for k in ("rtp", "probability", "frequency", "hit", "ci "))
            for r in range(r0 + 1, ws.max_row + 1):
                cell = ws.cell(r, c)
                if isinstance(cell.value, float):
                    cell.number_format = "0.0000%" if pct else "#,##0.0000"
            if t.title == "Summary" and c == 2:
                for r in range(r0 + 1, ws.max_row + 1):
                    label = str(ws.cell(r, 1).value or "").lower()
                    if isinstance(ws.cell(r, 2).value, float):
                        ws.cell(r, 2).number_format = "0.0000%" if any(k in label for k in ("rtp", "frequency")) else "#,##0.0000"
            width = max([len(str(col))] + [len(str(ws.cell(r, c).value or "")) for r in range(r0, min(ws.max_row, r0 + 200) + 1)])
            ws.column_dimensions[get_column_letter(c)].width = min(max(10, width + 2), 60)
        ws.freeze_panes = ws.cell(r0 + 1, 1)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


FORMATS = {"md": to_markdown, "html": to_html, "json": lambda d: json.dumps(d.to_dict(), indent=1, default=_num),
           "csv": to_csv_zip, "xlsx": to_xlsx}
MIME = {"md": "text/markdown", "html": "text/html", "json": "application/json", "csv": "application/zip",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


def render(d: ParData, fmt: str) -> bytes:
    if fmt not in FORMATS:
        raise ValueError(f"format must be one of {sorted(FORMATS)}")
    out = FORMATS[fmt](d)
    return out.encode("utf-8") if isinstance(out, str) else out


def write_par(d: ParData, path: str | Path, fmt: str | None = None) -> Path:
    path = Path(path)
    fmt = fmt or {".md": "md", ".html": "html", ".htm": "html", ".json": "json", ".zip": "csv", ".csv": "csv",
                  ".xlsx": "xlsx"}.get(path.suffix.lower())
    if fmt is None:
        raise ValueError("cannot infer format from the file name; pass --format")
    if fmt == "csv" and path.suffix.lower() != ".zip":
        path = path.with_suffix(".zip")
    path.write_bytes(render(d, fmt))
    return path
