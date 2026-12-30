"""get_ai_performance against a fake Semust API on localhost — never the real one.

Run from services/mcp (any Python with requirements.txt installed):

    python -m unittest discover -s tests -v

Checks what the Python layer owns: the path, the query parameters and their defaults, that
the project id is checked before it reaches a URL, the error format, and that the tool sits
in the gsc family where SEMUST_MCP_TOOLSETS=gsc finds it. What the numbers mean is the
backend's job (backend/pkg/functions/v2/search-console/ai-performance_test.go).
"""

import asyncio
import importlib.util
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(os.path.dirname(HERE), "semust_mcp.py")


class _FakeAPI(BaseHTTPRequestHandler):
    calls = []
    reply = (200, {"ok": True})

    def do_GET(self):
        _FakeAPI.calls.append({"method": self.command, "path": self.path, "headers": dict(self.headers)})
        status, payload = _FakeAPI.reply
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


_server = HTTPServer(("127.0.0.1", 0), _FakeAPI)
threading.Thread(target=_server.serve_forever, daemon=True).start()


def _load_server():
    """A private copy of the module pointed at this file's fake API (the other test files
    import their own copies against their own fake servers)."""
    os.environ["SEMUST_API_KEY"] = "smk_test_key"
    os.environ["SEMUST_BASE_URL"] = f"http://127.0.0.1:{_server.server_port}/v1/mcp"
    spec = importlib.util.spec_from_file_location("semust_mcp_ai_performance", SERVER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


m = _load_server()
PATH = "/v1/mcp/projects/p1/search-console/ai-performance"


def _last():
    u = urlsplit(_FakeAPI.calls[-1]["path"])
    return u.path, parse_qs(u.query)


class AIPerformanceToolTest(unittest.TestCase):
    def setUp(self):
        _FakeAPI.calls.clear()
        _FakeAPI.reply = (200, {"ok": True})

    def test_registered_in_the_gsc_family(self):
        tools = {t.name: t for t in asyncio.run(m.mcp.list_tools())}
        self.assertIn("get_ai_performance", tools)
        self.assertEqual(m.tool_family("get_ai_performance"), "gsc")
        doc = tools["get_ai_performance"].description
        # The model must learn from the tool itself what Google does not give.
        self.assertIn("2026-05-18", doc)
        self.assertIn("get_keywords", doc)
        self.assertIn("ai_rank_get_keywords", doc)

    def test_the_guide_points_ai_questions_here(self):
        self.assertIn("→ get_ai_performance", m.mcp.instructions)

    def test_defaults(self):
        out = m.get_ai_performance("p1", "2026-11-01", "2026-12-07")
        self.assertEqual(json.loads(out), {"ok": True})
        path, q = _last()
        self.assertEqual(path, PATH)
        self.assertEqual(q, {
            "start_date": ["2026-11-01"], "end_date": ["2026-12-07"],
            "search_type": ["web"], "limit": ["50"],
        })
        headers = _FakeAPI.calls[-1]["headers"]
        self.assertEqual(headers.get("X-API-Key"), "smk_test_key")
        self.assertEqual(headers.get("X-Semust-MCP-Version"), m.__version__)

    def test_discover_and_limit(self):
        m.get_ai_performance("p1", "2026-05-01", "2026-12-07", search_type="discover", limit=500)
        _, q = _last()
        self.assertEqual((q["search_type"], q["limit"], q["start_date"]), (["discover"], ["500"], ["2026-05-01"]))

    def test_empty_search_type_is_left_to_the_backend_default(self):
        m.get_ai_performance("p1", "2026-11-01", "2026-12-07", search_type="")
        _, q = _last()
        self.assertNotIn("search_type", q)

    def test_project_id_is_checked_before_the_url(self):
        with self.assertRaises(Exception):
            m.get_ai_performance("../p1", "2026-11-01", "2026-12-07")
        self.assertEqual(_FakeAPI.calls, [])

    def test_errors_carry_the_code(self):
        _FakeAPI.reply = (400, {"error": "invalid_request", "message": "search_type must be web or discover"})
        with self.assertRaises(m.SemustAPIError) as ctx:
            m.get_ai_performance("p1", "2026-11-01", "2026-12-07", search_type="image")
        self.assertTrue(str(ctx.exception).startswith("invalid_request: "))

    def test_version(self):
        self.assertEqual(m.__version__, "1.12.0")


if __name__ == "__main__":
    unittest.main()
