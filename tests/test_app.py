import json
import os
import sys
import threading
import unittest
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import app  # noqa: E402

SEEN = {}


class MockGateway(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        SEEN[self.path] = dict(self.headers)
        payloads = {
            "/user": {"login": "0xk1xHunter", "public_repos": 7, "followers": 3},
            "/user/repos?sort=updated&per_page=100": [
                {"full_name": "0xk1xHunter/bounty-radar", "updated_at": "2026-12-30T00:00:00Z",
                 "open_issues_count": 0, "private": False}
            ],
            "/notifications?per_page=50": [{"id": "1"}, {"id": "2"}],
            "/issues?filter=assigned&state=open&per_page=50": [{"id": 9}],
        }
        body = json.dumps(payloads.get(self.path, {})).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class TestBountyRadar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), MockGateway)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        os.environ["GITHUB_GATEWAY_BASE_URL"] = f"http://127.0.0.1:{cls.server.server_address[1]}"

    def test_days_left(self):
        self.assertEqual(app.days_left("2027-01-01", date(2026, 12, 30)), 2)
        self.assertIsNone(app.days_left("not-a-date", date(2026, 12, 30)))

    def test_briefing_via_connector_no_auth_header(self):
        app._cache["data"] = None
        d = app.briefing()
        self.assertTrue(d["github"]["connected"])
        self.assertEqual(d["github"]["login"], "0xk1xHunter")
        self.assertEqual(d["github"]["unread_notifications"], 2)
        for path, headers in SEEN.items():
            self.assertNotIn("Authorization", headers, path)
        dues = [i["days_left"] for i in d["deadlines"] if i["days_left"] is not None]
        self.assertEqual(dues, sorted(dues))
        self.assertTrue(d["suggested_actions"])

    def test_render_escapes(self):
        d = app.briefing()
        d["deadlines"] = [{"title": "<script>x</script>", "due": "2027-01-01",
                           "kind": "bounty", "note": "", "days_left": 2}]
        page = app.render(d)
        self.assertNotIn("<script>x</script>", page)
        self.assertIn("Bounty Radar", page)


if __name__ == "__main__":
    unittest.main()
