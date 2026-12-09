"""Append-only research artifacts and pre-match cuts."""
import datetime as dt

from sqlalchemy import DateTime, ForeignKey, Index, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.database import Base


class CalibrationArtifact(Base):
    __tablename__ = "calibration_shadow_artifacts"
    __table_args__ = (Index("ix_calibration_shadow_artifact_scope", "base_version_id", "competition", "trained_at"),)

    artifact_hash: Mapped[str] = mapped_column(String(64),primary_key=True)
    base_version_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id"))
    base_hash: Mapped[str] = mapped_column(String(64))
    competition: Mapped[str] = mapped_column(String(64))
    trained_at: Mapped[dt.datetime] = mapped_column(DateTime)
    payload: Mapped[dict] = mapped_column(JSON)


class CalibrationCut(Base):
    __tablename__ = "calibration_shadow_cuts"

    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"),primary_key=True)
    captured_at: Mapped[dt.datetime] = mapped_column(DateTime)
    payload: Mapped[dict] = mapped_column(JSON)
