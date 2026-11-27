import json

from slotmath.audit import AuditLog, round_record, verify_chain
from slotmath.engine import SlotGame
from slotmath.rng import DeterministicRNG


def _write(tmp_path, tiny, n=5):
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    game = SlotGame(tiny, DeterministicRNG(3))
    for i in range(n):
        log.append(round_record(game.play(2), tiny.fingerprint(), "deterministic", f"r{i}"))
    return path


def test_chain_intact_and_resumes(tmp_path, tiny):
    path = _write(tmp_path, tiny)
    assert verify_chain(path) == (True, 5, "chain intact")
    AuditLog(path).append({"round_id": "extra"})  # reopening continues the chain
    assert verify_chain(path)[0]


def test_tampered_record_detected(tmp_path, tiny):
    path = _write(tmp_path, tiny)
    lines = path.read_text().splitlines()
    rec = json.loads(lines[2])
    rec["win"] = rec["win"] + 1000
    lines[2] = json.dumps(rec, sort_keys=True)
    path.write_text("\n".join(lines) + "\n")
    ok, n, msg = verify_chain(path)
    assert not ok and n == 3 and "altered" in msg


def test_deleted_record_detected(tmp_path, tiny):
    path = _write(tmp_path, tiny)
    lines = path.read_text().splitlines()
    del lines[1]
    path.write_text("\n".join(lines) + "\n")
    ok, n, msg = verify_chain(path)
    assert not ok and n == 2 and "prev_hash" in msg
