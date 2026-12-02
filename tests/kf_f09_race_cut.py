"""kilnfire-09 红测争用：两路抢占位键「废品冲减互斥」，禁止无锁双成。

落败方只允许记 contention_traces 争用痕，正式吨位禁写。
"""
from __future__ import annotations

import threading

from tests.conftest import (
    SCRAP_LOCK_KEY,
    hold_inspect_lock,
    login,
    make_sealed_firing,
    seed_bay_with_formal_ton,
)


def _post_scrap(client, token_headers, fid, bay_code, barrier, box, idx):
    barrier.wait()
    # 每个线程独立连接，模拟两路并发请求
    r = client.post(
        "/api/inspect",
        headers=token_headers,
        json={
            "firing_id": fid,
            "grade": "废品",
            "qty": 10,
            "mode": "formal",
            "lock_key": "inspect-write",
            "bay_code": bay_code,
        },
    )
    box[idx] = r.status_code


def test_concurrent_scrap_cuts_only_one_writes_tonnage(client):
    h = login(client)
    bay_code = seed_bay_with_formal_ton(client, h, formal_ton=500)

    # 预开 N 个已封存窑次，每路请求各贴一张废品签，争同一占位键
    fids = []
    for i in range(6):
        fids.append(make_sealed_firing(client, h, f"F-RACE-{i:02d}"))
    hold_inspect_lock(client, h)

    n = len(fids)
    barrier = threading.Barrier(n)
    box: dict[int, int] = {}
    threads = [
        threading.Thread(target=_post_scrap, args=(client, h, fids[i], bay_code, barrier, box, i))
        for i in range(n)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    statuses = [box[i] for i in range(n)]
    winners = [s for s in statuses if s == 200]
    losers = [s for s in statuses if s == 409]
    # 无锁双成即事故：最多一路成功
    assert len(winners) == 1, f"废品冲减互斥失效，成功路数={len(winners)}: {statuses}"
    assert len(losers) == n - 1

    bay = next(b for b in client.get("/api/warehouse", headers=h).json()["bays"]
               if b["bay_code"] == bay_code)
    # 只有赢家那笔 10 吨落账
    assert bay["formal_ton"] == 490
    assert bay["scrap_ton"] == 10

    cuts = client.get("/api/warehouse/scrap-cuts", headers=h).json()["items"]
    assert len(cuts) == 1

    # 落败路连检选行都不得落库（只允许争用痕），正式吨位禁写
    lots = client.get("/api/inspect", headers=h).json()["items"]
    scrap_lots = [i for i in lots if i["grade"] == "废品"]
    assert len(scrap_lots) == 1
    assert scrap_lots[0]["id"] == cuts[0]["inspect_lot_id"]

    # 落败方只记争用痕：占位键上 lost 痕数 == 落败路数，且无额外吨位写
    locks = client.get("/api/locks", headers=h).json()
    traces = [t for t in locks["traces"] if t["lock_key"] == SCRAP_LOCK_KEY]
    lost = [t for t in traces if t["result"] == "lost"]
    won = [t for t in traces if t["result"] == "won"]
    assert len(lost) == n - 1
    assert len(won) == 1
    for t in lost:
        assert t["actor"] == "chief"


def test_scrap_mutex_is_independent_from_inspect_write_lock(client):
    """占位键独立：废品冲减互斥不得复用 inspect-write 行，禁交叉混写。"""
    h = login(client)
    bay_code = seed_bay_with_formal_ton(client, h, formal_ton=200)
    fid = make_sealed_firing(client, h, "F-RACE-KEY")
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
    # inspect-write 通用锁与废品互斥键各自独立成行，禁止交叉混写
    holders = {row["lock_key"]: row["holder"]
               for row in client.get("/api/locks", headers=h).json()["holders"]}
    assert holders.get("inspect-write") == "chief"
    assert holders.get(SCRAP_LOCK_KEY) == "chief"
    traces = client.get("/api/locks", headers=h).json()["traces"]
    assert SCRAP_LOCK_KEY in {t["lock_key"] for t in traces}
