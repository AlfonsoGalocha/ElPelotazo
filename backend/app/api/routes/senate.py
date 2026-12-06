"""Read-only Senate research reports."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.database import get_db
from backend.app.services.senate import SESSIONS, list_sessions

router = APIRouter(prefix="/bot-center/senate", tags=["senate"])


@router.get("/sessions")
def sessions(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=50), db: Session = Depends(get_db)):
    return list_sessions(db, page=page, size=size)


@router.get("/sessions/{session_id}")
def session_detail(session_id: int, db: Session = Depends(get_db)):
    row = db.execute(select(SESSIONS).where(SESSIONS.c.id == session_id)).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Sesión del Senado desconocida")
    detail = dict(row)
    payload = dict(detail["payload"])
    payload["comparison_count"] = len(payload.pop("comparisons", []))
    return {**detail, "payload": payload}


@router.get("/sessions/{session_id}/comparisons")
def comparisons(session_id: int, page: int = Query(1, ge=1), size: int = Query(15, ge=1, le=50),
                strategy: str | None = None, db: Session = Depends(get_db)):
    payload = db.scalar(select(SESSIONS.c.payload).where(SESSIONS.c.id == session_id))
    if payload is None:
        raise HTTPException(404, "Sesión del Senado desconocida")
    rows = [row for row in payload.get("comparisons", [])
            if not strategy or strategy in (row["left"], row["right"])]
    rows.sort(key=lambda row: (-row["matches"], row["id"]))
    return {"total": len(rows), "items": [
        {key: value for key, value in row.items() if key != "rows"}
        for row in rows[(page-1)*size:page*size]
    ]}


@router.get("/sessions/{session_id}/comparisons/{comparison_id}")
def comparison_detail(session_id: int, comparison_id: str, page: int = Query(1, ge=1),
                      db: Session = Depends(get_db)):
    payload = db.scalar(select(SESSIONS.c.payload).where(SESSIONS.c.id == session_id))
    match = next((row for row in (payload or {}).get("comparisons", []) if row["id"] == comparison_id), None)
    if match is None:
        raise HTTPException(404, "Comparación del Senado desconocida")
    return {**match, "total": len(match["rows"]), "rows": match["rows"][(page-1)*25:page*25]}
