"""Canonical, content-addressed helpers for inert Skill Candidate proposals."""

from __future__ import annotations

import hashlib
from typing import Any

from orgos_api.experience_fingerprint import canonical_json


def canonical_candidate_proposal_json(proposal: dict[str, Any]) -> str:
    """Serialize a proposal deterministically without interpreting it as executable code."""
    if not isinstance(proposal, dict):
        raise ValueError("Candidate proposal must be a JSON object")
    try:
        return canonical_json(proposal)
    except (TypeError, ValueError) as exc:
        raise ValueError("Candidate proposal must contain finite JSON values only") from exc


def canonical_candidate_proposal_hash(proposal: dict[str, Any]) -> str:
    """Return the SHA-256 digest of the canonical proposal representation."""
    return hashlib.sha256(
        canonical_candidate_proposal_json(proposal).encode("utf-8")
    ).hexdigest()
