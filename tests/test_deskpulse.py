import contextlib
import io
import json
import socket
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import main as deskpulse  # noqa: E402


class TestDeskPulse(unittest.TestCase):
    def test_format_duration(self) -> None:
        self.assertEqual(deskpulse.format_duration(45), "45s")
        self.assertEqual(deskpulse.format_duration(125), "2m 5s")
        self.assertEqual(deskpulse.format_duration(3661), "1h 1m 1s")
        self.assertEqual(deskpulse.format_duration(90061), "1d 1h 1m 1s")

    def test_collect_snapshot_with_local_tcp_target(self) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
            srv.bind(("127.0.0.1", 0))
            srv.listen(1)
            port = srv.getsockname()[1]

            snap = deskpulse.collect_snapshot(
                targets=[f"127.0.0.1:{port}"],
                session_start=time.monotonic() - 10,
                break_mins=50,
            )
            self.assertEqual(snap["version"], "0.1.0")
            self.assertGreaterEqual(snap["cpu"]["cores"], 1)
            self.assertGreater(snap["disk"]["total_gb"], 0)
            self.assertEqual(len(snap["hosts"]), 1)
            self.assertTrue(snap["hosts"][0]["online"])
            self.assertIsNotNone(snap["hosts"][0]["latency_ms"])
            self.assertFalse(snap["uptime"]["break_due"])

    def test_cli_json_and_terminal_output(self) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
            srv.bind(("127.0.0.1", 0))
            srv.listen(5)
            port = srv.getsockname()[1]

            buf_json = io.StringIO()
            with contextlib.redirect_stdout(buf_json):
                rc = deskpulse.main(["--target", f"127.0.0.1:{port}", "--json"])
            self.assertEqual(rc, 0)
            parsed = json.loads(buf_json.getvalue())
            self.assertEqual(parsed["hosts"][0]["target"], f"127.0.0.1:{port}")
            self.assertTrue(parsed["hosts"][0]["online"])

            buf_txt = io.StringIO()
            with contextlib.redirect_stdout(buf_txt):
                rc2 = deskpulse.main(["--target", f"127.0.0.1:{port}"])
            self.assertEqual(rc2, 0)
            out = buf_txt.getvalue()
            self.assertIn("DeskPulse v0.1.0", out)
            self.assertIn("CPU :", out)
            self.assertIn("Disk:", out)
            self.assertIn("[UP  ]", out)

    def test_live_mode_iterations(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = deskpulse.main(["--live", "--iterations", "2", "--interval", "0.1", "--target", "127.0.0.1:1", "--json"])
        self.assertEqual(rc, 0)
        lines = [ln for ln in buf.getvalue().splitlines() if ln.strip()]
        self.assertEqual(len(lines), 2)
        self.assertEqual(json.loads(lines[0])["version"], "0.1.0")


if __name__ == "__main__":
    unittest.main()
