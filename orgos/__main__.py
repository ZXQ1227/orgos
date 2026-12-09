"""CLI entrypoint for OrgOS v2 (`python3 -m orgos`)."""

from __future__ import annotations

import argparse
import signal
import sys
import webbrowser
from pathlib import Path

from orgos.engine import OrgOSEngine
from orgos.llm import OpenAICompatClient
from orgos.server import OrgOSHTTPServer


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OrgOS v2 — Minimal Viable Autonomous AI Company OS")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8787, help="Bind port (default: 8787)")
    parser.add_argument(
        "--workspace",
        default="./workspace",
        help="Path to company workspace directory (default: ./workspace)",
    )
    parser.add_argument("--open-browser", action="store_true", help="Open the workbench in the default browser")
    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parent.parent
    workspace_path = Path(args.workspace).expanduser().resolve()
    engine = OrgOSEngine(workspace_root=workspace_path, repo_root=repo_root)
    server = OrgOSHTTPServer((args.host, args.port), engine)
    url = f"http://{args.host}:{server.server_port}"
    mode = "OpenAI-Compatible API" if OpenAICompatClient(engine.config).has_live_credentials else "Local Demo Mode (configure API key in Settings)"

    print(f"OrgOS v2 running at {url}")
    print(f"Workspace : {workspace_path}")
    print(f"Provider  : {mode}")
    print("Press Ctrl+C to stop.")

    if args.open_browser:
        webbrowser.open(url)

    def _shutdown(_signum: int, _frame: object) -> None:
        server.shutdown()

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        engine.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
