"""kilnfire-09 红测甲：废品签须冲减货位正式吨（同事务甲路径）。

夹具「废品签仍进货位正式吨」：货位先有 100 正式吨，再对同一窑次贴废品签 30。
事故现状：废品签落库后货位正式吨仍按成品累进/不冲减。
"""
from __future__ import annotations

from tests.conftest import (
    SCRAP_LOCK_KEY,
    hold_inspect_lock,
    login,
    make_sealed_firing,
    seed_bay_with_formal_ton,
)


def _bay(client, h, bay_code):
    bays = client.get("/api/warehouse", headers=h).json()["bays"]
    return next(b for b in bays if b["bay_code"] == bay_code)


def test_scrap_tag_cuts_formal_ton_in_same_transaction(client):
    h = login(client)
    bay_code = seed_bay_with_formal_ton(client, h, formal_ton=100)
    before = _bay(client, h, bay_code)
    assert before["formal_ton"] == 100
    assert before["scrap_ton"] == 0

    fid = make_sealed_firing(client, h, "F-SCRAP-09")
    hold_inspect_lock(client, h)
    r = client.post(
        "/api/inspect",
        headers=h,
        json={
            "firing_id": fid,
            "grade": "废品",
            "qty": 30,
            "mode": "formal",
            "lock_key": "inspect-write",
            "bay_code": bay_code,
        },
    )
    assert r.status_code == 200, r.text
    lot = r.json()
    assert lot["grade"] == "废品"

    after = _bay(client, h, bay_code)
    # 废品签必须冲减货位正式吨，禁止按成品累进
    assert after["formal_ton"] == 70
    assert after["scrap_ton"] == 30

    # 冲减痕迹须独立成册，且与废品签、货位可双向追
    cuts = client.get("/api/warehouse/scrap-cuts", headers=h).json()["items"]
    assert len(cuts) == 1
    cut = cuts[0]
    assert cut["inspect_lot_id"] == lot["id"]
    assert cut["bay_code"] == bay_code
    assert cut["cut_qty"] == 30
    assert cut["firing_id"] == fid


def test_scrap_cut_never_overdrafts_formal_ton(client):
    h = login(client)
    bay_code = seed_bay_with_formal_ton(client, h, formal_ton=10)
    fid = make_sealed_firing(client, h, "F-SCRAP-OVER")
    hold_inspect_lock(client, h)
    r = client.post(
        "/api/inspect",
        headers=h,
        json={
            "firing_id": fid,
            "grade": "废品",
            "qty": 40,
            "mode": "formal",
            "lock_key": "inspect-write",
            "bay_code": bay_code,
        },
    )
    # 冲减后不得为负：整笔拒绝，正式吨无脏增也无脏减
    assert r.status_code == 409
    bay = _bay(client, h, bay_code)
    assert bay["formal_ton"] == 10
    assert bay["scrap_ton"] == 0
    cuts = client.get("/api/warehouse/scrap-cuts", headers=h).json()["items"]
    assert cuts == []


def test_shadow_scrap_does_not_touch_formal_ton(client):
    """乙路径隔离：影子废品签在升正前禁止重算/冲减正式吨。"""
    h = login(client)
    bay_code = seed_bay_with_formal_ton(client, h, formal_ton=100)
    fid = make_sealed_firing(client, h, "F-SCRAP-SHADOW")
    r = client.post(
        "/api/inspect",
        headers=h,
        json={
            "firing_id": fid,
            "grade": "废品",
            "qty": 25,
            "mode": "shadow",
            "bay_code": bay_code,
        },
    )
    assert r.status_code == 200
    assert "shadow_id" in r.json()
    bay = _bay(client, h, bay_code)
    assert bay["formal_ton"] == 100
    assert bay["scrap_ton"] == 0
    cuts = client.get("/api/warehouse/scrap-cuts", headers=h).json()["items"]
    assert cuts == []


def test_non_scrap_formal_path_unchanged_and_no_mutex(client):
    """非废品正式检选保持原路径：不抢废品互斥键，不碰货位吨。"""
    h = login(client)
    fid = make_sealed_firing(client, h, "F-NONSCRAP")
    hold_inspect_lock(client, h)
    r = client.post(
        "/api/inspect",
        headers=h,
        json={
            "firing_id": fid,
            "grade": "合格",
            "qty": 18,
            "mode": "formal",
            "lock_key": "inspect-write",
        },
    )
    assert r.status_code == 200
    assert r.json()["is_scrap"] == 0
    locks = client.get("/api/locks", headers=h).json()
    assert all(t["lock_key"] != SCRAP_LOCK_KEY for t in locks["traces"])
    assert all(row["lock_key"] != SCRAP_LOCK_KEY for row in locks["holders"])


def test_scrap_cut_is_audited_under_dedicated_mutex_key(client):
    h = login(client)
    bay_code = seed_bay_with_formal_ton(client, h, formal_ton=50)
    fid = make_sealed_firing(client, h, "F-SCRAP-AUDIT")
    hold_inspect_lock(client, h)
    r = client.post(
        "/api/inspect",
        headers=h,
        json={
            "firing_id": fid,
            "grade": "废品",
            "qty": 20,
            "mode": "formal",
            "lock_key": "inspect-write",
            "bay_code": bay_code,
        },
    )
    assert r.status_code == 200
    events = client.get("/api/audit?limit=200", headers=h).json()["items"]
    actions = [e["action"] for e in events]
    assert "warehouse.scrap_cut" in actions
    # 占位键「废品冲减互斥」须独立成行持锁（TTL 内），争用痕同时留 won
    locks = client.get("/api/locks", headers=h).json()
    keys = [row["lock_key"] for row in locks["holders"]]
    assert SCRAP_LOCK_KEY in keys
    assert any(t["lock_key"] == SCRAP_LOCK_KEY and t["result"] == "won" for t in locks["traces"])
