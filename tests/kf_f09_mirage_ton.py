"""kilnfire-09 红测乙：货位仓页禁止把废品签映成有效成品（假绿）。

事故现状：废品批次仍能走 /api/warehouse/puts 入仓，货位仓页把废品吨
与合格成品吨同列展示成绿色可用库存。
"""
from __future__ import annotations

from tests.conftest import hold_inspect_lock, login, make_sealed_firing, seed_bay_with_formal_ton


def test_warehouse_rejects_put_for_scrap_lot(client):
    h = login(client)
    bay_code = seed_bay_with_formal_ton(client, h, formal_ton=100)
    fid = make_sealed_firing(client, h, "F-MIRAGE-01")
    hold_inspect_lock(client, h)
    scrap_lot = client.post(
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
    # 即便废品签被受理，也绝不允许再按成品入仓
    if scrap_lot.status_code == 200:
        lot_id = scrap_lot.json()["id"]
        r = client.post(
            "/api/warehouse/puts",
            headers=h,
            json={"inspect_lot_id": lot_id, "bay_code": bay_code, "qty": 30},
        )
        assert r.status_code == 409
        assert "废品" in r.json()["detail"]

    overview = client.get("/api/warehouse", headers=h).json()
    bay = next(b for b in overview["bays"] if b["bay_code"] == bay_code)
    # used（成品占用）不得把废品吨算成有效成品
    assert bay["used"] == 100
    # 正式吨与废品吨必须分列，同屏可辨，禁止假绿
    assert "formal_ton" in bay and "scrap_ton" in bay
    scrap_puts = [p for p in overview["puts"] if p.get("is_scrap")]
    assert scrap_puts == []


def test_bay_payload_keeps_formal_and_scrap_columns_separate(client):
    h = login(client)
    bay_code = seed_bay_with_formal_ton(client, h, formal_ton=80)
    fid = make_sealed_firing(client, h, "F-MIRAGE-02")
    hold_inspect_lock(client, h)
    r = client.post(
        "/api/inspect",
        headers=h,
        json={
            "firing_id": fid,
            "grade": "废品",
            "qty": 15,
            "mode": "formal",
            "lock_key": "inspect-write",
            "bay_code": bay_code,
        },
    )
    assert r.status_code == 200
    bay = next(
        b for b in client.get("/api/warehouse", headers=h).json()["bays"]
        if b["bay_code"] == bay_code
    )
    assert bay["formal_ton"] == 65
    assert bay["scrap_ton"] == 15
    assert bay["used"] == 80
    # 废品签冲减后吨位列同屏：两列同时返回，前端不得只渲染其中一列
    rendered_keys = set(bay.keys())
    assert {"formal_ton", "scrap_ton", "used", "capacity"}.issubset(rendered_keys)


def test_scrap_lot_flagged_in_inspect_listing(client):
    """检选列表必须显式带废品标，货位仓页不得把它当有效成品渲染。"""
    h = login(client)
    bay_code = seed_bay_with_formal_ton(client, h, bay_code="W-FLAG", formal_ton=100)
    fid = make_sealed_firing(client, h, "F-MIRAGE-03")
    hold_inspect_lock(client, h)
    r = client.post(
        "/api/inspect",
        headers=h,
        json={
            "firing_id": fid,
            "grade": "废品",
            "qty": 12,
            "mode": "formal",
            "lock_key": "inspect-write",
            "bay_code": bay_code,
        },
    )
    assert r.status_code == 200
    items = client.get("/api/inspect", headers=h).json()["items"]
    scrap = next(i for i in items if i["id"] == r.json()["id"])
    assert scrap["grade"] == "废品"
    assert bool(scrap["is_scrap"]) is True
