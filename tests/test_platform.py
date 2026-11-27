import json
import threading
import urllib.error
import urllib.request

import pytest

from slotmath.audit import verify_chain
from slotmath.engine import verify_round
from slotmath.gameserver.api import serve
from slotmath.gameserver.service import Forbidden, GameService, NoFunds, Pending, ServiceError, TooFast
from slotmath.gameserver.store import Store
from slotmath.gameserver.wallet import LocalWallet, WalletError
from slotmath.jurisdiction import Product

from conftest import tiny_dict


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t

    def tick(self, s=10.0):
        self.t += s


class FlakyWallet(LocalWallet):
    """Credits fail while `down` is True (simulates an operator wallet outage)."""

    def __init__(self, store):
        super().__init__(store)
        self.down = False

    def credit(self, *a, **k):
        if self.down:
            raise WalletError("wallet timeout")
        return super().credit(*a, **k)


def make(tmp_path, juris=None, rng="system", wallet_cls=LocalWallet, game=None, **prod):
    (tmp_path / "tiny.json").write_text(json.dumps(tiny_dict(**(game or {}))))
    jp = tmp_path / "j.json"
    jp.write_text(json.dumps({"code": "TEST", "name": "Test", "currency": "EUR", **(juris or {})}))
    pd = {"id": "tiny", "game": "tiny.json", "jurisdiction": str(jp), "line_bets": [1, 2, 5, 50],
          "default_line_bet": 1, "currency": "EUR", "rng": rng, **prod}
    (tmp_path / "p.json").write_text(json.dumps(pd))
    store = Store(tmp_path / "db.sqlite")
    wallet = wallet_cls(store)
    clock = Clock()
    svc = GameService([Product.load(tmp_path / "p.json")], store, wallet,
                      audit_path=str(tmp_path / "audit.jsonl"), clock=clock, demo=True)
    return svc, wallet, clock


def open_funded(svc, amount=10_000, **kw):
    s = svc.open_session("p1", "tiny", **kw)
    svc.demo_deposit(s["session_id"], amount)
    return s["session_id"]


def test_spin_settles_money(tmp_path):
    svc, wallet, clock = make(tmp_path)
    sid = open_funded(svc, 1000)
    r = svc.spin(sid, 5, "req-1")
    assert r["status"] == "COMPLETED"
    assert r["total_bet"] == 20
    assert wallet.balance("p1") == 1000 - 20 + r["win"]
    assert r["base"]["window"] and len(r["base"]["stops"]) == 3


def test_request_id_is_idempotent(tmp_path):
    svc, wallet, clock = make(tmp_path)
    sid = open_funded(svc, 1000)
    a = svc.spin(sid, 1, "same")
    bal = wallet.balance("p1")
    clock.tick()
    b = svc.spin(sid, 1, "same")
    assert a["round_id"] == b["round_id"] and wallet.balance("p1") == bal


def test_insufficient_funds_draws_no_outcome(tmp_path):
    svc, wallet, clock = make(tmp_path)
    sid = svc.open_session("p1", "tiny")["session_id"]
    with pytest.raises(NoFunds):
        svc.spin(sid, 1, "r")
    row = svc.store.one("SELECT status, outcome FROM rounds")
    assert row["status"] == "VOID" and row["outcome"] is None


def test_min_round_duration_enforced_server_side(tmp_path):
    svc, wallet, clock = make(tmp_path, juris={"min_round_ms": 2500})
    sid = open_funded(svc)
    svc.spin(sid, 1)
    clock.tick(1.0)
    with pytest.raises(TooFast):
        svc.spin(sid, 1)
    clock.tick(1.6)
    svc.spin(sid, 1)


def test_stake_limits(tmp_path):
    svc, wallet, clock = make(tmp_path, juris={"max_stake": 200, "max_stake_by_age": [{"max_age": 24, "max_stake": 8}]},
                              line_bets=[1, 2, 5, 50])
    # product line bet 50 x 4 lines = 200 <= 200 passes compliance; young players get <= 8
    young = open_funded(svc, age=20)
    assert svc.session_state(young)["settings"]["line_bets"] == [1, 2]
    with pytest.raises(Forbidden):
        svc.spin(young, 5)
    with pytest.raises(Forbidden):
        svc.spin(young, 3)  # not a configured level


def test_wallet_outage_recovery_pays_exactly_once(tmp_path):
    svc, wallet, clock = make(tmp_path, wallet_cls=FlakyWallet)
    sid = open_funded(svc, 100_000)
    wallet.down = True
    for _ in range(200):
        r = svc.spin(sid, 1)
        clock.tick()
        if r["status"] == "DEBITED":
            break
    else:
        pytest.fail("no winning round in 200 spins")
    win = r["win"]
    before = wallet.balance("p1")
    with pytest.raises(Pending):
        svc.spin(sid, 1)                      # cannot continue until the win is paid
    wallet.down = False
    assert svc.recover()["settled"] == 1
    assert svc.recover()["settled"] == 0       # nothing left; no double credit
    assert wallet.balance("p1") == before + win
    assert svc.get_round(sid, r["round_id"])["status"] == "COMPLETED"


def test_crash_before_outcome_is_refunded(tmp_path):
    svc, wallet, clock = make(tmp_path)
    sid = open_funded(svc, 1000)
    # simulate: round inserted + bet debited, process died before the outcome was stored
    with svc.store.tx() as c:
        c.execute("INSERT INTO rounds (id, session, player, product, status, line_bet, total_bet, config, created) "
                  "VALUES ('crash', ?, 'p1', 'tiny', 'NEW', 1, 4, 'x', 0)", (sid,))
    wallet.debit("p1", 4, "bet:crash", "crash")
    assert wallet.balance("p1") == 996
    # restart
    p = Product.load(tmp_path / "p.json")
    svc2 = GameService([p], svc.store, wallet, clock=clock)
    assert wallet.balance("p1") == 1000
    assert svc2.store.one("SELECT status FROM rounds WHERE id='crash'")["status"] == "VOID"


def test_unfinished_round_and_recall(tmp_path):
    svc, wallet, clock = make(tmp_path)
    sid = open_funded(svc)
    r = svc.spin(sid, 1)
    state = svc.session_state(sid)
    assert state["unfinished_round"]["round_id"] == r["round_id"]   # client may resume it
    svc.ack(sid, r["round_id"])
    assert svc.session_state(sid)["unfinished_round"] is None
    clock.tick()
    svc.spin(sid, 2)
    hist = svc.history(sid)
    assert [h["line_bet"] for h in hist] == [2, 1]
    assert verify_chain(tmp_path / "audit.jsonl")[0]


def test_provably_fair_rotation_verifies(tmp_path):
    svc, wallet, clock = make(tmp_path, rng="provably_fair",
                              game={"free_spins": {"awards": {"2": 2}, "multiplier": 2}})
    sid = open_funded(svc, client_seed="abc")
    commit = svc.session_state(sid)["provably_fair"]["commitment"]
    rounds = []
    for _ in range(15):
        rounds.append(svc.spin(sid, 1))
        clock.tick()
    rev = svc.rotate_seed(sid, "next-seed")["revealed"]
    assert rev["commitment"] == commit and rev["nonces_used"] == 15
    cfg = svc.products["tiny"].product.game
    for r in rounds:
        o = verify_round(cfg, rev["server_seed"], commit, "abc", r["nonce"])
        assert list(o.base.stops) == r["base"]["stops"]
        assert [list(s.stops) for s in o.free_spins] == [f["stops"] for f in r["free_spins"]]
        assert o.total_credits * r["line_bet"] == r["win"]
    st = svc.session_state(sid)["provably_fair"]
    assert st["next_nonce"] == 0 and st["client_seed"] == "next-seed" and st["commitment"] != commit


def test_noncompliant_product_refuses_to_start(tmp_path):
    with pytest.raises(ServiceError, match="compliance"):
        make(tmp_path, juris={"autoplay": False}, autoplay=True)


def test_http_api_end_to_end(tmp_path):
    svc, wallet, clock = make(tmp_path)
    httpd = serve(svc, "127.0.0.1", 0)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    def call(method, path, body=None):
        req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body else None,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    try:
        assert call("GET", "/api/products")[1][0]["id"] == "tiny"
        code, s = call("POST", "/api/session", {"player_id": "web", "product_id": "tiny"})
        assert code == 200 and s["game"]["reels"] == 3
        sid = s["session_id"]
        assert call("POST", "/api/spin", {"session_id": sid, "line_bet": 1})[0] == 402
        call("POST", "/api/demo/deposit", {"session_id": sid, "amount": 500})
        clock.tick()
        code, r = call("POST", "/api/spin", {"session_id": sid, "line_bet": 1, "request_id": "x"})
        assert code == 200 and r["status"] == "COMPLETED"
        assert call("POST", "/api/ack", {"session_id": sid, "round_id": r["round_id"]})[0] == 200
        assert len(call("GET", f"/api/history?session_id={sid}")[1]) == 2  # VOID + completed
        assert call("GET", "/api/session/nope")[0] == 404
        with urllib.request.urlopen(base + "/") as page:
            assert b"Slot Math Engine" in page.read()
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(base + "/../pyproject.toml")
    finally:
        httpd.shutdown()
