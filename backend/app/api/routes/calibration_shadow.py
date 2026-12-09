"""Read-only views of the experimental calibration registry."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from backend.app.calibration_shadow.service import report, utcnow
from backend.app.db.database import get_db
from backend.app.db.models.calibration_shadow import CalibrationArtifact
from backend.app.services.strategy_shadow import BANDS

router = APIRouter(prefix="/publications/calibration-shadow", tags=["publications"])


@router.get("")
def shadow_report(
    response: Response,
    limit: Literal["10", "20", "30", "50", "100"] | None = None,
    scope: Literal["all", "no_corners", "corners_only"] = "all",
    band: str = "principal",
    competition: str | None = None,
    db: Session = Depends(get_db),
):
    if band not in BANDS:
        raise HTTPException(422, "Unknown odds band")
    response.headers["Cache-Control"] = "no-store"
    return report(db, utcnow(), int(limit) if limit else None, scope, band, competition)


@router.get("/artifacts/{artifact_hash}")
def shadow_artifact(artifact_hash: str, db: Session = Depends(get_db)):
    artifact = db.get(CalibrationArtifact, artifact_hash)
    if artifact is None:
        raise HTTPException(404, "Calibration artifact unavailable")
    return {"hash": artifact.artifact_hash, **artifact.payload}
