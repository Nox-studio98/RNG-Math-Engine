"""Game packages: import a math model + a frontend build and run them locally.

Package layout (a directory or a .zip of it)::

    slotgame.json        manifest (see below)
    math/...             one of:
                           * game.json               (slotmath schema)
                           * reels.csv, paytable.csv, paylines.csv, rules.json
                           * <any>.xlsx with sheets Reels, Paytable, Paylines, Rules
                             (optional FreeReels)
    frontend/...         static build: index.html + assets (optional; built-in UI otherwise)

Manifest ``slotgame.json``::

    {
      "id": "my_game",                    letters, digits, '-', '_'
      "name": "My Game",                  optional, overrides the math name
      "math": "math/par.xlsx",            file or directory
      "frontend": "frontend",             optional
      "expected_rtp": 0.9642,             optional: import FAILS if the exact RTP differs
      "rtp_tolerance": 0.0001,            optional, default 0.0001 (0.01%)
      "products": [                       optional, default [{"jurisdiction": "GENERIC"}]
        {"jurisdiction": "UKGC", "line_bets": [1, 2, 5, 10, 25], "rng": "system"}
      ]
    }

Tabular math formats
--------------------
* Reels: one column per reel, header ``Reel1..ReelN``; strips may differ in
  length (empty cells at the bottom are ignored).
* Paytable: first column ``symbol``, remaining headers are the counts
  (``3,4,5``); values are pays x line bet; empty = no pay.
* Paylines: one row per line, one column per reel, row index 0 = top.
  An optional header row is skipped.
* Rules (``rules.json`` or sheet ``Rules`` with ``key | value`` rows):
  ``name, rows, wild, scatter, scatter_pays, free_spins_awards,
  free_spins_multiplier, free_spins_retrigger, max_win_x``. In the sheet,
  maps are written ``3:2, 4:10, 5:50``.
"""

from __future__ import annotations

import csv
import json
import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import ConfigError, GameConfig

MANIFEST = "slotgame.json"
MAX_ZIP_FILES = 5_000
MAX_ZIP_BYTES = 200 * 1024 * 1024


class PackageError(ValueError):
    pass


# ------------------------------------------------------------- tabular math
def _parse_map(v: Any) -> dict[int, int]:
    if v in (None, ""):
        return {}
    if isinstance(v, dict):
        return {int(k): int(x) for k, x in v.items()}
    out = {}
    for part in str(v).replace(";", ",").split(","):
        if part.strip():
            k, _, x = part.partition(":")
            out[int(k.strip())] = int(float(x.strip()))
    return out


def _truthy(v: Any, default: bool) -> bool:
    if v in (None, ""):
        return default
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "y", "on", "có")


def _cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _reels_from_rows(rows: list[list[Any]]) -> list[list[str]]:
    rows = [[_cell(c) for c in r] for r in rows if any(_cell(c) for c in r)]
    if not rows:
        raise PackageError("reels table is empty")
    header = rows[0]
    if all(h.lower().startswith("reel") for h in header if h):
        rows = rows[1:]
    n = max(len(r) for r in rows)
    reels: list[list[str]] = [[] for _ in range(n)]
    for r in rows:
        for i in range(n):
            s = r[i] if i < len(r) else ""
            if s:
                reels[i].append(s)
    return [r for r in reels if r]


def _paytable_from_rows(rows: list[list[Any]]) -> dict[str, dict[int, int]]:
    rows = [[_cell(c) for c in r] for r in rows if any(_cell(c) for c in r)]
    if len(rows) < 2:
        raise PackageError("paytable needs a header row and at least one symbol")
    try:
        counts = [int(float(h)) for h in rows[0][1:] if h]
    except ValueError as exc:
        raise PackageError(f"paytable header must be: symbol, <count>, <count>... ({exc})") from exc
    table: dict[str, dict[int, int]] = {}
    for r in rows[1:]:
        sym = r[0]
        pays = {}
        for k, v in zip(counts, r[1:]):
            if v not in ("", "-", "0"):
                pays[k] = int(float(v))
        table[sym] = pays
    return table


def _paylines_from_rows(rows: list[list[Any]]) -> list[list[int]]:
    lines = []
    for r in rows:
        cells = [_cell(c) for c in r if _cell(c) != ""]
        if not cells:
            continue
        try:
            lines.append([int(float(c)) for c in cells])
        except ValueError:
            if lines:
                raise PackageError(f"payline row is not numeric: {cells}")
            continue  # header
    return lines


def _assemble(reels, paytable, paylines, rules: dict[str, Any], free_reels=None) -> dict[str, Any]:
    d: dict[str, Any] = {
        "name": str(rules.get("name") or "Imported game"),
        "rows": int(float(rules.get("rows") or 3)),
        "reels": reels,
        "paylines": paylines,
        "paytable": {s: {str(k): v for k, v in p.items()} for s, p in paytable.items()},
        "wild": _cell(rules.get("wild")) or None,
        "scatter": _cell(rules.get("scatter")) or None,
        "scatter_pays": {str(k): v for k, v in _parse_map(rules.get("scatter_pays")).items()},
    }
    awards = _parse_map(rules.get("free_spins_awards"))
    if awards:
        d["free_spins"] = {
            "awards": {str(k): v for k, v in awards.items()},
            "multiplier": int(float(rules.get("free_spins_multiplier") or 1)),
            "retrigger": _truthy(rules.get("free_spins_retrigger"), True),
        }
        if free_reels:
            d["free_spins"]["reels"] = free_reels
    if rules.get("max_win_x") not in (None, ""):
        d["max_win_x"] = int(float(rules["max_win_x"]))
    return d


def _read_csv(p: Path) -> list[list[str]]:
    with open(p, newline="", encoding="utf-8-sig") as fh:
        sample = fh.read(4096)
        fh.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        return [row for row in csv.reader(fh, dialect)]


def math_from_csv_dir(d: Path) -> dict[str, Any]:
    need = ["reels.csv", "paytable.csv", "paylines.csv"]
    missing = [n for n in need if not (d / n).exists()]
    if missing:
        raise PackageError(f"{d}: missing {', '.join(missing)}")
    rules = json.loads((d / "rules.json").read_text(encoding="utf-8")) if (d / "rules.json").exists() else {}
    free = _reels_from_rows(_read_csv(d / "free_reels.csv")) if (d / "free_reels.csv").exists() else None
    return _assemble(_reels_from_rows(_read_csv(d / "reels.csv")), _paytable_from_rows(_read_csv(d / "paytable.csv")),
                     _paylines_from_rows(_read_csv(d / "paylines.csv")), rules, free)


def math_from_xlsx(p: Path) -> dict[str, Any]:
    try:
        import openpyxl
    except ImportError as exc:
        raise PackageError("Excel math needs openpyxl: pip install 'slotmath[excel]'") from exc
    wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
    names = {n.lower(): n for n in wb.sheetnames}

    def sheet(name: str, required: bool = True):
        if name.lower() not in names:
            if required:
                raise PackageError(f"{p.name}: missing sheet '{name}' (have {wb.sheetnames})")
            return None
        return [list(r) for r in wb[names[name.lower()]].iter_rows(values_only=True)]

    rules_rows = sheet("Rules", required=False) or []
    rules = {_cell(r[0]).lower(): r[1] for r in rules_rows if r and _cell(r[0]) and len(r) > 1}
    free_rows = sheet("FreeReels", required=False)
    return _assemble(_reels_from_rows(sheet("Reels")), _paytable_from_rows(sheet("Paytable")),
                     _paylines_from_rows(sheet("Paylines")), rules,
                     _reels_from_rows(free_rows) if free_rows else None)


def load_math(path: str | Path, name: str | None = None) -> GameConfig:
    """Load a math model from JSON, a CSV directory or an Excel workbook."""
    p = Path(path)
    if p.is_dir():
        if (p / "game.json").exists():
            data = json.loads((p / "game.json").read_text(encoding="utf-8"))
        else:
            data = math_from_csv_dir(p)
    elif p.suffix.lower() == ".json":
        data = json.loads(p.read_text(encoding="utf-8"))
        if data.get("type") == "engine":
            from slotengine import EngineError, Game

            if name:
                data["name"] = name
            try:
                return Game(data)   # type: ignore[return-value]
            except EngineError as exc:
                raise PackageError(str(exc)) from exc
        if data.get("type") == "grid":
            from .grid import GridConfig

            if name:
                data["name"] = name
            try:
                return GridConfig.from_dict(data)  # type: ignore[return-value]
            except ConfigError as exc:
                raise PackageError(str(exc)) from exc
    elif p.suffix.lower() in (".xlsx", ".xlsm"):
        data = math_from_xlsx(p)
    else:
        raise PackageError(f"unsupported math source: {p}")
    if name:
        data["name"] = name
    try:
        return GameConfig.from_dict(data)
    except ConfigError as exc:
        raise PackageError(str(exc)) from exc


def export_math_csv(cfg: GameConfig, d: Path) -> None:
    """Write a config as the CSV package format (round-trips with ``math_from_csv_dir``)."""
    d.mkdir(parents=True, exist_ok=True)
    n = max(cfg.reel_lengths)
    with open(d / "reels.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow([f"Reel{i + 1}" for i in range(cfg.n_reels)])
        for r in range(n):
            w.writerow([s[r] if r < len(s) else "" for s in cfg.reels])
    counts = sorted({k for p in cfg.paytable.values() for k in p})
    with open(d / "paytable.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["symbol", *counts])
        for s, p in cfg.paytable.items():
            w.writerow([s, *[p.get(k, "") for k in counts]])
    with open(d / "paylines.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow([f"Reel{i + 1}" for i in range(cfg.n_reels)])
        w.writerows(cfg.paylines)
    rules: dict[str, Any] = {"name": cfg.name, "rows": cfg.rows, "wild": cfg.wild, "scatter": cfg.scatter,
                             "scatter_pays": {str(k): v for k, v in cfg.scatter_pays.items()}}
    if cfg.free_spins:
        rules["free_spins_awards"] = {str(k): v for k, v in cfg.free_spins.awards.items()}
        rules["free_spins_multiplier"] = cfg.free_spins.multiplier
        rules["free_spins_retrigger"] = cfg.free_spins.retrigger
    if cfg.max_win_x:
        rules["max_win_x"] = cfg.max_win_x
    (d / "rules.json").write_text(json.dumps(rules, indent=2), encoding="utf-8")


# ------------------------------------------------------------------ import
def _safe_extract(zpath: Path, dest: Path) -> Path:
    with zipfile.ZipFile(zpath) as z:
        infos = z.infolist()
        if len(infos) > MAX_ZIP_FILES or sum(i.file_size for i in infos) > MAX_ZIP_BYTES:
            raise PackageError("zip too large")
        root = dest.resolve()
        for i in infos:
            target = (dest / i.filename).resolve()
            if root not in target.parents and target != root:
                raise PackageError(f"unsafe path in zip: {i.filename}")
            if i.external_attr >> 16 & 0o170000 == 0o120000:
                raise PackageError(f"symlink in zip not allowed: {i.filename}")
        z.extractall(dest)
    # allow a single top-level folder inside the zip
    if not (dest / MANIFEST).exists():
        subs = [p for p in dest.iterdir() if p.is_dir()]
        if len(subs) == 1 and (subs[0] / MANIFEST).exists():
            return subs[0]
    return dest


@dataclass
class ImportReport:
    id: str
    game_path: Path
    par_path: Path
    frontend_path: Path | None
    rtp: float
    expected_rtp: float | None
    products: list[tuple[Path, list]] = field(default_factory=list)  # (product path, findings)

    @property
    def ok(self) -> bool:
        from .jurisdiction import compliance_ok

        rtp_ok = self.expected_rtp is None or self._rtp_ok
        return rtp_ok and all(compliance_ok(f) for _, f in self.products)

    _rtp_ok: bool = True


def _inside(base: Path, rel: str) -> Path:
    p = (base / rel).resolve()
    if base.resolve() not in p.parents and p != base.resolve():
        raise PackageError(f"path escapes the package: {rel}")
    return p


def import_package(src: str | Path, root: str | Path, progress=None) -> ImportReport:
    """Validate and install a package under ``root`` (games/, packages/, products/, docs/)."""
    from .games import compute_math, is_grid
    from .jurisdiction import Product, check_compliance, load_jurisdiction
    from .par import dump_config, grid_par_sheet, par_sheet

    src, root = Path(src), Path(root)
    with tempfile.TemporaryDirectory() as tmp:
        base = src
        if src.is_file() and src.suffix.lower() == ".zip":
            base = _safe_extract(src, Path(tmp))
        if not (base / MANIFEST).exists():
            raise PackageError(f"{MANIFEST} not found in {src}")
        man = json.loads((base / MANIFEST).read_text(encoding="utf-8"))
        gid = str(man.get("id", ""))
        if not gid or not gid.replace("_", "").replace("-", "").isalnum() or len(gid) > 64:
            raise PackageError("manifest 'id' is required: letters, digits, '-', '_' (max 64)")
        if "math" not in man:
            raise PackageError("manifest 'math' is required")

        cfg = load_math(_inside(base, man["math"]), man.get("name"))
        for sub in ("games", "products", "docs", "packages"):
            (root / sub).mkdir(parents=True, exist_ok=True)

        gm = compute_math(cfg, rounds=int(man.get("sim_rounds", 1_000_000)), progress=progress)
        expected = man.get("expected_rtp")
        tol = float(man.get("rtp_tolerance", 0.0001))
        if hasattr(gm, "half_width"):  # simulated: the claim must sit inside the statistical uncertainty
            tol = max(tol, gm.half_width())
        report = ImportReport(gid, root / "games" / f"{gid}.json", root / "docs" / f"PAR_{gid}.md", None,
                              gm.rtp_paid, float(expected) if expected is not None else None)
        if expected is not None:
            report._rtp_ok = abs(gm.rtp_paid - float(expected)) <= tol
            if not report._rtp_ok:
                raise PackageError(
                    f"RTP mismatch: math team states {float(expected):.4%}, exact engine computation is "
                    f"{gm.rtp_paid:.6%} (tolerance {tol:.4%}). Fix the math file or the stated RTP.")

        report.game_path.write_text(dump_config(cfg) + "\n", encoding="utf-8")
        if getattr(cfg, "kind", "") == "engine":
            from slotengine.par import par_sheet as engine_par
            from .games import engine_math

            report.par_path.write_text(engine_par(cfg, {m: (gm if m == "base" else engine_math(cfg, int(man.get("sim_rounds", 1_000_000)), mode=m))
                                                        for m in cfg.modes}), encoding="utf-8")
        else:
            report.par_path.write_text(grid_par_sheet(cfg, gm) if is_grid(cfg) else par_sheet(cfg, gm), encoding="utf-8")

        fe_rel = None
        if man.get("frontend"):
            fe_src = _inside(base, man["frontend"])
            if not (fe_src / "index.html").is_file():
                raise PackageError(f"frontend '{man['frontend']}' has no index.html")
            fe_dst = root / "packages" / gid / "frontend"
            if fe_dst.exists():
                shutil.rmtree(fe_dst)
            shutil.copytree(fe_src, fe_dst, symlinks=False)
            report.frontend_path = fe_dst
            fe_rel = f"../packages/{gid}/frontend"

        for spec in man.get("products") or [{"jurisdiction": "GENERIC"}]:
            j = load_jurisdiction(spec["jurisdiction"])
            line_bets = [int(b) for b in spec.get("line_bets", [1, 2, 5, 10, 25])]
            if j.max_stake is not None:
                line_bets = [b for b in line_bets if b * cfg.n_lines <= j.max_stake] or line_bets[:1]
            prod = {
                "id": spec.get("id", f"{gid}_{j.code.lower()}"),
                "game": f"../games/{gid}.json",
                "jurisdiction": j.code,
                "currency": spec.get("currency", j.currency),
                "line_bets": line_bets,
                "default_line_bet": spec.get("default_line_bet", line_bets[0]),
                "rng": spec.get("rng", "system"),
                "autoplay": bool(spec.get("autoplay", j.autoplay)) and j.autoplay,
                "turbo": bool(spec.get("turbo", j.turbo)) and j.turbo,
                "min_round_ms": max(int(spec.get("min_round_ms", 0)), j.min_round_ms or 0),
                "provider": spec.get("provider", man.get("provider", "own_rgs")),
            }
            if spec.get("max_autoplay_rounds"):
                prod["max_autoplay_rounds"] = int(spec["max_autoplay_rounds"])
            if fe_rel:
                prod["frontend"] = fe_rel
            pp = root / "products" / f"{prod['id']}.json"
            pp.write_text(json.dumps(prod, indent=2) + "\n", encoding="utf-8")
            report.products.append((pp, check_compliance(Product.load(pp), gm)))
        return report
