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
    return dict(row)
