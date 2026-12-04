from __future__ import annotations

import pytest

from orgos_api.experience_candidate import (
    canonical_candidate_proposal_hash,
    canonical_candidate_proposal_json,
)


def test_candidate_proposal_hash_is_independent_of_object_key_order() -> None:
    first = {"name": "Evidence summary", "steps": [{"kind": "inspect", "input": {"b": 2, "a": 1}}]}
    second = {"steps": [{"input": {"a": 1, "b": 2}, "kind": "inspect"}], "name": "Evidence summary"}

    assert canonical_candidate_proposal_json(first) == canonical_candidate_proposal_json(second)
    assert canonical_candidate_proposal_hash(first) == canonical_candidate_proposal_hash(second)


def test_candidate_proposal_hash_preserves_ordered_steps() -> None:
    first = {"steps": [{"kind": "inspect"}, {"kind": "summarize"}]}
    second = {"steps": [{"kind": "summarize"}, {"kind": "inspect"}]}

    assert canonical_candidate_proposal_hash(first) != canonical_candidate_proposal_hash(second)


@pytest.mark.parametrize("proposal", [None, [], "not-an-object", 1])
def test_candidate_proposal_requires_json_object(proposal: object) -> None:
    with pytest.raises(ValueError, match="JSON object"):
        canonical_candidate_proposal_json(proposal)  # type: ignore[arg-type]


def test_candidate_proposal_rejects_non_finite_numbers() -> None:
    with pytest.raises(ValueError, match="finite JSON"):
        canonical_candidate_proposal_json({"threshold": float("nan")})
