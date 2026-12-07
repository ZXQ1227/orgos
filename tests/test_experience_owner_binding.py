from uuid import uuid4

from orgos_api.experience_service import _experience_owner_filter


def test_human_experience_owner_filter_preserves_legacy_and_requires_active_binding():
    organization_id = uuid4()
    actor = {"iss": "orgos", "sub": "human:alice", "actor_type": "human"}
    statement = _experience_owner_filter(
        __import__("orgos_api.models", fromlist=["Experience"]).Experience,
        organization_id,
        actor,
    )
    sql = str(statement)
    assert "experiences.owner_model" in sql
    assert "experiences.owner_issuer" in sql
    assert "experience_owner_bindings.status" not in sql


def test_delegated_agent_experience_owner_filter_uses_exact_user_agent_scope():
    from orgos_api.models import Experience

    agent_id = uuid4()
    actor = {
        "iss": "orgos",
        "sub": "human:alice",
        "actor_type": "human",
        "agent_ids": [str(agent_id)],
        "delegation": {"run_id": str(uuid4())},
    }
    sql = str(_experience_owner_filter(Experience, uuid4(), actor))
    assert "experiences.owner_agent_id" in sql
    assert "experiences.owner_model" in sql
    assert "experiences.owner_issuer" not in sql
    assert "experience_owner_bindings.status" in sql
