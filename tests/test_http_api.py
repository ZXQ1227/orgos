"""Integration tests for the OrgOS v2 HTTP + SSE server."""

from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

from orgos.engine import OrgOSEngine
from orgos.server import OrgOSHTTPServer


class HTTPServerIntegrationTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self._tmp.name) / "ws"
        self.engine = OrgOSEngine(workspace_root=self.ws)
        self.engine.update_config({"api_key": "", "api_base_url": "https://api.openai.com/v1"})
        self.server = OrgOSHTTPServer(("127.0.0.1", 0), self.engine)
        self.port = self.server.server_port
        self.base = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.engine.close()
        self._tmp.cleanup()

    def _req(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            f"{self.base}{path}",
            data=data,
            headers={"Content-Type": "application/json"},
            method=method,
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_web_ui_and_full_api_lifecycle(self) -> None:
        # 1. Embedded HTML/CSS/JS and official logo served directly
        with urllib.request.urlopen(f"{self.base}/", timeout=5) as resp:
            html = resp.read().decode("utf-8")
            self.assertEqual(resp.status, 200)
            self.assertIn("OrgOS — Autonomous AI Company", html)
            self.assertIn("/orgos-icon.png", html)
            self.assertNotIn("OrgOS Studio", html)

        with urllib.request.urlopen(f"{self.base}/orgos-icon.png", timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get("Content-Type"), "image/png")
            self.assertTrue(resp.read().startswith(b"\x89PNG"))

        # 2. Bootstrap state
        code, boot = self._req("GET", "/api/bootstrap")
        self.assertEqual(code, 200)
        self.assertEqual(boot["mode"], "demo")
        self.assertGreaterEqual(len(boot["roles"]), 4)
        self.assertGreaterEqual(len(boot["skills"]), 2)

        # 3. Launch a mission via POST /api/missions and poll until completed
        code, created = self._req("POST", "/api/missions", {"goal": "Prepare a crisp product launch plan."})
        self.assertEqual(code, 201)
        mid = created["mission"]["mission_id"]

        detail = None
        for _ in range(100):
            _, detail = self._req("GET", f"/api/missions/{mid}")
            if detail["mission"]["status"] in ("completed", "failed"):
                break
            time.sleep(0.05)

        self.assertIsNotNone(detail)
        self.assertEqual(detail["mission"]["status"], "completed")
        self.assertGreaterEqual(len(detail["deliverables"]), 3)

        # 4. Read a produced deliverable via API
        rel_path = detail["deliverables"][0]["rel_path"]
        code, file_data = self._req("GET", f"/api/deliverables/read?path={rel_path}")
        self.assertEqual(code, 200)
        self.assertIn("## Executive Summary", file_data["content"])

        # 5. Create & verify a custom skill via API
        code, sk = self._req(
            "POST",
            "/api/skills",
            {
                "name": "incident-triage",
                "description": "Triage production incidents with root-cause checklist.",
                "instructions": "# Incident Triage\n\n1. Capture timeline.\n2. Isolate root cause.\n",
            },
        )
        self.assertEqual(code, 200)
        self.assertFalse(sk["skill"]["verified"])

        code, ver = self._req("POST", "/api/skills/incident-triage/verify", {})
        self.assertEqual(code, 200)
        self.assertTrue(ver["ok"])


if __name__ == "__main__":
    unittest.main()
