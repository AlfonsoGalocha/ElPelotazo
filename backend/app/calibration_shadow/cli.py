"""Reproduce the certified temporal experiment from persisted sporting labels."""
import argparse
import json
from pathlib import Path

from backend.app.calibration_shadow.protocol import at
from backend.app.calibration_shadow.service import train, utcnow
from backend.app.db.database import SessionLocal, engine
from backend.app.db.models.calibration_shadow import CalibrationArtifact, CalibrationCut


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--register", action="store_true", help="Append models to the experimental registry")
    args = parser.parse_args()
    if args.register:
        CalibrationArtifact.__table__.create(engine, checkfirst=True)
        CalibrationCut.__table__.create(engine, checkfirst=True)
    with SessionLocal() as db:
        as_of = at(args.as_of) if args.as_of else utcnow()
        if as_of > utcnow():
            parser.error("--as-of must be in the past")
        result = train(db, as_of)
        if args.register:
            db.commit()
    data = json.dumps(result, indent=2, allow_nan=False)
    if args.output:
        args.output.write_text(data + "\n")
    else:
        print(data)


if __name__ == "__main__":
    main()
