"""End-to-end closed-loop tests: Goal -> Recruit -> DAG -> Risk Approval -> Steering -> Deliverables -> Evolution."""

from __future__ import annotations

import tempfile
import threading
import time
import unittest
from pathlib import Path

from orgos.engine import OrgOSEngine, parse_explicit_invocations
from orgos.roles import get_role
from orgos.skills import list_skills


class ClosedLoopEngineTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self._tmp.name) / "ws"
        self.engine = OrgOSEngine(workspace_root=self.ws)
        # Ensure clean demo mode even if host has env vars
        self.engine.update_config({"api_key": "", "api_base_url": "https://api.openai.com/v1"})

    def tearDown(self) -> None:
        self.engine.close()
        self._tmp.cleanup()

    def test_explicit_invocation_parser(self) -> None:
        parsed = parse_explicit_invocations("Please use {role:engineering} with {skill:structured-deliverable} and {tool:file_actions}")
        self.assertEqual(parsed["roles"], ["engineering"])
        self.assertEqual(parsed["skills"], ["structured-deliverable"])
        self.assertEqual(parsed["tools"], ["file_actions"])

    def test_full_closed_loop_with_auto_recruit_and_self_evolution(self) -> None:
        mission = self.engine.db.create_mission(
            goal="Design a growth and SEO launch strategy for OrgOS with concrete deliverables."
        )
        result = self.engine.run_mission(mission["mission_id"])

        self.assertEqual(result["status"], "completed")
        self.assertTrue(result["final_report"])
        self.assertIn("能力自演化沉淀", result["evolution_summary"])

        # 1. Auto-recruited specialist role persisted to disk as Markdown
        recruited = get_role(self.ws, "growth-strategist")
        self.assertIsNotNone(recruited)
        self.assertTrue((self.ws / "org/roles/growth-strategist.md").is_file())

        # 2. All DAG tasks completed
        tasks = self.engine.db.list_tasks(mission["mission_id"])
        self.assertGreaterEqual(len(tasks), 3)
        self.assertTrue(all(t["status"] == "completed" for t in tasks))

        # 3. Structured deliverables written to workspace/deliverables/<mission_id>/
        delivs = self.engine.db.list_deliverables(mission["mission_id"])
        self.assertGreaterEqual(len(delivs), 3)
        for d in delivs:
            self.assertTrue((self.ws / d["rel_path"]).is_file())

        # 4. Evolution memory & verified evolved skill persisted for future missions
        evo_entries = self.engine.memory.list_entries(scope="evolution")
        self.assertGreaterEqual(len(evo_entries), 1)
        skill_names = {s.name for s in list_skills(self.ws)}
        self.assertTrue(any(name.startswith("playbook-") for name in skill_names))
        evolved_skill = next(s for s in list_skills(self.ws) if s.name.startswith("playbook-"))
        self.assertTrue(evolved_skill.verified)

    def test_risk_approval_pause_and_resume(self) -> None:
        """A risky L3 shell command pauses execution until the operator approves it."""
        mission = self.engine.start_mission_async(
            "Run a workspace cleanup check with risk approval verification."
        )
        mid = mission["mission_id"]

        # Approve pending L3 approvals as tasks hit the risk gate, and inject steering on first pause
        approved_ids: set[str] = set()
        steered = False
        done = None
        for _ in range(120):
            aprs = [a for a in self.engine.db.list_approvals(mid) if a["status"] == "pending"]
            for apr in aprs:
                self.assertEqual(apr["risk_level"], "L3")
                if not steered:
                    steer_msg = self.engine.inject_steering(
                        mid, "Keep the QA checklist concise and highlight zero-infra."
                    )
                    self.assertEqual(steer_msg["kind"], "steering")
                    steered = True
                resolved = self.engine.resolve_approval(
                    apr["approval_id"], approved=True, note="Approved in test"
                )
                self.assertEqual(resolved["status"], "approved")
                approved_ids.add(apr["approval_id"])

            cur = self.engine.db.get_mission(mid)
            if cur and cur["status"] in ("completed", "failed"):
                done = cur
                break
            time.sleep(0.05)

        self.assertGreaterEqual(len(approved_ids), 1, "Expected at least one L3 approval gate")
        self.assertIsNotNone(done)
        self.assertEqual(done["status"], "completed")

    def test_streaming_tokens_and_same_mission_followup(self) -> None:
        sub = self.engine.subscribe()
        mission = self.engine.db.create_mission(goal="Launch a minimal developer tool.")
        mid = mission["mission_id"]
        res1 = self.engine.run_mission(mid)
        self.assertEqual(res1["status"], "completed")
        tasks_before = len(self.engine.db.list_tasks(mid))

        # Drain SSE queue and confirm stream_token events were emitted
        stream_events = []
        while not sub.empty():
            pkt = sub.get_nowait()
            if pkt["event"] == "stream_token":
                stream_events.append(pkt["data"])
        self.engine.unsubscribe(sub)
        self.assertGreater(len(stream_events), 0, "Expected live stream_token events during execution")

        # Multi-turn follow-up inside the SAME mission
        res2 = self.engine.continue_mission(mid, "请把定价策略和代码实现细节再补充一份迭代文档。")
        self.assertEqual(res2["status"], "completed")
        tasks_after = self.engine.db.list_tasks(mid)
        self.assertGreater(len(tasks_after), tasks_before)
        delivs = self.engine.db.list_deliverables(mid)
        self.assertGreaterEqual(len(delivs), 4)


if __name__ == "__main__":
    unittest.main()
