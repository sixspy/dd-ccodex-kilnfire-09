"""出窑检选：必须对齐已封存窑次。"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend import auth, db
from backend import locks_svc

router = APIRouter(prefix="/api/inspect", tags=["inspect"])

SCRAP_GRADE = "废品"


class InspectIn(BaseModel):
    firing_id: int
    grade: str
    qty: int = Field(gt=0, le=100000)
    note: str = ""
    lock_key: str = "inspect-write"
    mode: str = "formal"  # formal | shadow
    bay_code: str | None = None  # 废品签冲减货位正式吨所需


@router.get("")
def list_lots(_user=Depends(auth.current_user)):
    conn = db.connect()
    try:
        items = db.rows(
            conn,
            """
            SELECT i.*, f.run_no, f.sealed
            FROM inspect_lots i JOIN firings f ON f.id=i.firing_id
            ORDER BY i.id DESC
            """,
        )
        for it in items:
            it["is_scrap"] = 1 if it["grade"] == SCRAP_GRADE else 0
        return {
            "items": items,
            "shadow": db.rows(conn, "SELECT * FROM shadow_inspect ORDER BY id DESC LIMIT 50"),
        }
    finally:
        conn.close()


@router.post("")
def create_lot(body: InspectIn, user=Depends(auth.current_user)):
    if body.grade not in {"优等", "合格", "次品", "废品"}:
        raise HTTPException(status_code=400, detail="非法等级")
    conn = db.connect()
    try:
        firing = db.one(conn, "SELECT * FROM firings WHERE id=?", (body.firing_id,))
        if not firing:
            raise HTTPException(status_code=404, detail="窑次不存在")
        now = datetime.now(timezone.utc).isoformat()
        if body.mode == "shadow":
            cur = conn.execute(
                "INSERT INTO shadow_inspect(firing_id, payload, created_at, status) VALUES (?,?,?,?)",
                (body.firing_id, json.dumps(body.model_dump(), ensure_ascii=False), now, "pending"),
            )
            db.audit(conn, user["username"], "inspect.shadow", f"firing:{body.firing_id}", body.model_dump())
            conn.commit()
            return {"shadow_id": cur.lastrowid, "status": "pending"}

        # formal path: must align sealed curve in same logical write
        locks_svc.require_holder(conn, body.lock_key, user["username"])
        if not firing["sealed"]:
            raise HTTPException(status_code=409, detail="窑次曲线未封存，正式检选禁止落库")
        seal = db.one(conn, "SELECT * FROM curve_seals WHERE firing_id=?", (body.firing_id,))
        if not seal:
            raise HTTPException(status_code=409, detail="缺少封存戳，账实不齐")

        if body.grade == SCRAP_GRADE:
            return _create_scrap_lot(conn, body, user, now)

        cur = conn.execute(
            """
            INSERT INTO inspect_lots(firing_id, grade, qty, aligned_seal, created_at, operator, note)
            VALUES (?,?,?,1,?,?,?)
            """,
            (body.firing_id, body.grade, body.qty, now, user["username"], body.note),
        )
        lid = cur.lastrowid
        db.audit(conn, user["username"], "inspect.formal", f"lot:{lid}", body.model_dump())
        conn.commit()
        row = db.one(conn, "SELECT * FROM inspect_lots WHERE id=?", (lid,))
        row["is_scrap"] = 0
        return row
    finally:
        conn.close()


def _create_scrap_lot(conn, body, user, now: str) -> dict:
    """甲路径：废品签 + 货位正式吨冲减同事务，独立占位键串行化。"""
    if not body.bay_code:
        raise HTTPException(status_code=400, detail="废品签必须指定冲减货位 bay_code")
    # 先前的校验 SELECT 已在本连接开启延迟读事务并占住快照；先结束它，
    # 再以 IMMEDIATE 开全新写事务：拿到数据库写锁后读到的 holder 必为最新已提交态
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        try:
            locks_svc.try_acquire_scrap_mutex(conn, user["username"])
        except HTTPException:
            # 落败：只留争用痕即提交，检选行与正式吨位禁写
            conn.commit()
            raise
        bay = db.one(conn, "SELECT * FROM warehouse_slots WHERE bay_code=?", (body.bay_code,))
        if not bay:
            conn.rollback()
            raise HTTPException(status_code=404, detail="冲减货位不存在")
        if bay["formal_ton"] - body.qty < 0:
            conn.rollback()
            raise HTTPException(status_code=409, detail="废品冲减后货位正式吨为负，整笔拒绝")
        cur = conn.execute(
            """
            INSERT INTO inspect_lots(firing_id, grade, qty, aligned_seal, created_at, operator, note)
            VALUES (?,?,?,1,?,?,?)
            """,
            (body.firing_id, body.grade, body.qty, now, user["username"], body.note),
        )
        lid = cur.lastrowid
        conn.execute(
            "UPDATE warehouse_slots SET formal_ton=formal_ton-?, scrap_ton=scrap_ton+? WHERE bay_code=?",
            (body.qty, body.qty, body.bay_code),
        )
        conn.execute(
            """
            INSERT INTO scrap_cut_ledger(inspect_lot_id, firing_id, bay_code, cut_qty,
              lock_key, created_at, operator)
            VALUES (?,?,?,?,?,?,?)
            """,
            (
                lid,
                body.firing_id,
                body.bay_code,
                body.qty,
                locks_svc.SCRAP_CUT_LOCK_KEY,
                now,
                user["username"],
            ),
        )
        db.audit(conn, user["username"], "inspect.formal", f"lot:{lid}", body.model_dump())
        db.audit(
            conn,
            user["username"],
            "warehouse.scrap_cut",
            f"bay:{body.bay_code}",
            {"inspect_lot_id": lid, "firing_id": body.firing_id, "cut_qty": body.qty},
        )
        # 占位键跨事务持有至 TTL：同窗口并发路读得到持锁人而落败，杜绝无锁双成
        conn.commit()
    except HTTPException:
        raise
    except Exception:
        conn.rollback()
        raise
    row = db.one(conn, "SELECT * FROM inspect_lots WHERE id=?", (lid,))
    row["is_scrap"] = 1
    return row
