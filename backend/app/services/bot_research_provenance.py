"""Capture only references already available to the operational bot."""
from hashlib import sha256
import json


def decision_provenance(capture, match_id, kickoff, pick):
    reference = pick.get("reference") or {}
    fields = ("market", "price", "bookmaker", "probability", "prediction_id", "prediction_at",
              "model_version_id", "corrected_model_version_id", "quote_id", "recorded_at", "fetched_at")
    evidence = {k: pick.get(k) for k in fields}
    evidence.update(match_id=match_id, capture_at=capture.captured_at.isoformat(), kickoff=kickoff.isoformat(),
                    policy=capture.payload.get("selection_policy_version") or capture.payload.get("version"),
                    reference_ids=sorted(reference.get("quote_ids") or []), version="bot-prematch-evidence-v1")
    return {**evidence, "sha256": sha256(json.dumps(evidence, sort_keys=True).encode()).hexdigest()}
