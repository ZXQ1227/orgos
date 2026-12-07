"""API-facing exports for the shared, deterministic Candidate evaluation suite."""

from orgos_domain.candidate_evaluation import (
    SUITE_DEFINITION,
    build_evaluation_projection,
    SUITE_VERSION,
    build_evaluation_projection,
    build_synthetic_fixtures,
    canonical_json,
    digest,
    evaluate_candidate_payload,
)

__all__ = [
    "SUITE_DEFINITION",
    "build_evaluation_projection",
    "SUITE_VERSION",
    "build_evaluation_projection",
    "build_synthetic_fixtures",
    "canonical_json",
    "digest",
    "evaluate_candidate_payload",
]
