"""Regression tests for Stage 1 Robots calibration API & dual-condition persistence (`REQ-7.1`, `REQ-7.3`, `REQ-7.4`).

Run from the repo root:  uv run pytest app/server/tests/test_robots_calibration.py
"""

import json
import logging
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import asyncio

from robocup_web import robots as robots_module
from robocup_web.app import create_app
from robocup_web.procs import CommandError
from robocup_web.robots import RealRobots

ROBOT_A = "XRP-T1"
ROBOT_B = "XRP-T2"


class DummyBridge:
    def __init__(self):
        self.latest = {}

    def set_robot_latencies(self, latencies):
        self.latest = dict(latencies)


class Stage1CalibrateApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="robots_stage1_calib_"))
        self._patch = patch.object(robots_module, "PROFILES_DIR", self.tmp)
        self._patch.start()
        self.bridge = DummyBridge()
        self.robots = RealRobots(bridge=self.bridge)
        self.robots.add(ROBOT_A)
        self.robots.add(ROBOT_B)

    def tearDown(self):
        self.robots.close()
        self._patch.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _row(self, name=ROBOT_A, mgr=None):
        target = mgr or self.robots
        return next(r for r in target.status()["robots"] if r["name"] == name)

    def test_req_7_4_dual_condition_profiles_switch_without_overwriting_and_sync_latency(self):
        self.robots.follow(ROBOT_A, 2)

        # Tune unloaded (a)
        self.robots.calibrate(
            ROBOT_A,
            mode="manual",
            condition="unloaded",
            manual={
                "deadband_forward": 0.12,
                "forward_scale": 1.08,
                "trim_deg": 3.5,
                "lag_ms": 110.0,
            },
        )
        row = self._row(ROBOT_A)
        self.assertEqual(row["calibration_mode"], "manual")
        self.assertEqual(row["active_condition"], "unloaded")
        self.assertAlmostEqual(row["manual_calibration"]["forward_scale"], 1.08)
        self.assertAlmostEqual(row["calibration_profiles"]["with_ball"]["forward_scale"], 1.00)
        self.assertAlmostEqual(self.bridge.latest.get(2, 0.0), 0.11, places=5)

        # Tune with_ball (b) ? must NOT overwrite unloaded (a)!
        self.robots.calibrate(
            ROBOT_A,
            mode="manual",
            condition="with_ball",
            manual={
                "deadband_forward": 0.18,
                "forward_scale": 1.24,
                "spin_trim": -0.07,
                "lag_ms": 160.0,
            },
        )
        row = self._row(ROBOT_A)
        self.assertEqual(row["active_condition"], "with_ball")
        self.assertAlmostEqual(row["manual_calibration"]["forward_scale"], 1.24)
        self.assertAlmostEqual(row["calibration_profiles"]["unloaded"]["forward_scale"], 1.08)
        self.assertAlmostEqual(row["calibration_profiles"]["unloaded"]["trim_deg"], 3.5)
        self.assertAlmostEqual(self.bridge.latest.get(2, 0.0), 0.16, places=5)

        # One-click switch back to unloaded without sending a `manual` dict
        self.robots.calibrate(ROBOT_A, condition="unloaded")
        row = self._row(ROBOT_A)
        self.assertEqual(row["calibration_mode"], "manual")
        self.assertEqual(row["active_condition"], "unloaded")
        self.assertAlmostEqual(row["manual_calibration"]["forward_scale"], 1.08)
        self.assertAlmostEqual(row["calibration_profiles"]["with_ball"]["forward_scale"], 1.24)
        self.assertAlmostEqual(self.bridge.latest.get(2, 0.0), 0.11, places=5)

        # Robot B remains completely isolated at uncalibrated defaults
        row_b = self._row(ROBOT_B)
        self.assertEqual(row_b["calibration_mode"], "off")
        self.assertAlmostEqual(row_b["manual_calibration"]["forward_scale"], 1.00)

    def test_off_mode_preserves_saved_profiles_and_restart_reloads_disk_state(self):
        self.robots.follow(ROBOT_A, 0)
        self.robots.calibrate(
            ROBOT_A,
            mode="manual",
            condition="with_ball",
            manual={"forward_scale": 1.18, "turn_cw_scale": 1.12, "lag_ms": 140.0},
        )
        # Turn calibration Off: bridge latency clears, but saved profiles persist!
        self.robots.calibrate(ROBOT_A, mode="off")
        row_off = self._row(ROBOT_A)
        self.assertEqual(row_off["calibration_mode"], "off")
        self.assertEqual(self.bridge.latest, {})
        self.assertAlmostEqual(row_off["calibration_profiles"]["with_ball"]["forward_scale"], 1.18)

        # Re-enabling manual restores saved with_ball profile immediately
        self.robots.calibrate(ROBOT_A, mode="manual", condition="with_ball")
        self.assertEqual(self._row(ROBOT_A)["calibration_mode"], "manual")
        self.assertAlmostEqual(self.bridge.latest.get(0, 0.0), 0.14, places=5)

        # Simulate server restart: new RealRobots instance reloads calibration.json automatically
        restarted = RealRobots(bridge=DummyBridge())
        try:
            restarted.add(ROBOT_A)
            restarted_row = self._row(ROBOT_A, mgr=restarted)
            self.assertEqual(restarted_row["calibration_mode"], "manual")
            self.assertEqual(restarted_row["active_condition"], "with_ball")
            self.assertAlmostEqual(restarted_row["manual_calibration"]["turn_cw_scale"], 1.12)
        finally:
            restarted.close()

    def test_req_7_3_corrupt_or_out_of_range_json_logs_warning_and_falls_back_to_defaults(self):
        # 1. Corrupt JSON file
        corrupt_robot = "XRP-BAD1"
        (self.tmp / corrupt_robot).mkdir(parents=True)
        (self.tmp / corrupt_robot / "calibration.json").write_text("{not valid json", encoding="utf-8")
        with self.assertLogs("robocup_web.robots", level=logging.WARNING) as cm:
            self.robots.add(corrupt_robot)
        self.assertTrue(any("corrupt" in msg.lower() for msg in cm.output))
        row1 = self._row(corrupt_robot)
        self.assertEqual(row1["calibration_mode"], "off")
        self.assertAlmostEqual(row1["manual_calibration"]["forward_scale"], 1.0)
        self.assertAlmostEqual(row1["manual_calibration"]["lag_ms"], 0.0)

        # 2. Out-of-bounds parameter inside calibration.json
        oob_robot = "XRP-BAD2"
        (self.tmp / oob_robot).mkdir(parents=True)
        (self.tmp / oob_robot / "calibration.json").write_text(
            json.dumps({
                "mode": "manual",
                "active_condition": "unloaded",
                "profiles": {"unloaded": {"forward_scale": 99.0}, "with_ball": {"lag_ms": -50.0}},
            }),
            encoding="utf-8",
        )
        with self.assertLogs("robocup_web.robots", level=logging.WARNING):
            self.robots.add(oob_robot)
        row2 = self._row(oob_robot)
        self.assertEqual(row2["calibration_mode"], "off")
        self.assertAlmostEqual(row2["calibration_profiles"]["unloaded"]["forward_scale"], 1.0)
        self.assertAlmostEqual(row2["calibration_profiles"]["with_ball"]["lag_ms"], 0.0)

        # 3. Legacy single-dict `manual` migration
        legacy_robot = "XRP-LEG"
        (self.tmp / legacy_robot).mkdir(parents=True)
        (self.tmp / legacy_robot / "calibration.json").write_text(
            json.dumps({
                "mode": "manual",
                "manual": {"deadband": 0.14, "turn_scale": 0.92, "trim_deg": -4.0, "lag_ms": 90.0},
            }),
            encoding="utf-8",
        )
        self.robots.add(legacy_robot)
        row3 = self._row(legacy_robot)
        self.assertEqual(row3["calibration_mode"], "manual")
        self.assertAlmostEqual(row3["manual_calibration"]["deadband_forward"], 0.14)
        self.assertAlmostEqual(row3["manual_calibration"]["turn_ccw_scale"], 0.92)
        self.assertAlmostEqual(row3["manual_calibration"]["turn_cw_scale"], 0.92)

    def test_req_7_1_http_endpoint_rejects_invalid_types_out_of_bounds_and_removed_fields(self):
        app = create_app()

        async def asgi_call(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
            raw = json.dumps(body).encode("utf-8") if body is not None else b""
            sent = False
            status_code = 500
            chunks: list[bytes] = []

            async def receive():
                nonlocal sent
                if not sent:
                    sent = True
                    return {"type": "http.request", "body": raw, "more_body": False}
                return {"type": "http.disconnect"}

            async def send(message):
                nonlocal status_code
                if message["type"] == "http.response.start":
                    status_code = message["status"]
                elif message["type"] == "http.response.body":
                    chunks.append(message.get("body", b""))

            scope = {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": method,
                "scheme": "http",
                "path": path,
                "raw_path": path.encode("ascii"),
                "query_string": b"",
                "headers": [(b"content-type", b"application/json"), (b"host", b"testserver")],
                "client": ("127.0.0.1", 12345),
                "server": ("testserver", 80),
            }
            await app(scope, receive, send)
            return status_code, json.loads(b"".join(chunks).decode("utf-8"))

        async def scenario():
            code_add, _ = await asgi_call("POST", "/api/v1/robots/add", {"name": "XRP-HTTP"})
            self.assertEqual(code_add, 200)
            try:
                code_ok, _ = await asgi_call(
                    "POST",
                    "/api/v1/robots/calibrate",
                    {
                        "name": "XRP-HTTP",
                        "mode": "manual",
                        "condition": "unloaded",
                        "manual": {"deadband_forward": 0.15, "forward_scale": 1.10, "lag_ms": 100},
                    },
                )
                self.assertEqual(code_ok, 200)

                bad_payloads = [
                    {"name": "XRP-HTTP", "mode": "profile"},
                    {"name": "XRP-HTTP", "role": "striker"},
                    {"name": "XRP-HTTP", "profile": "20261210.json"},
                    {"name": "XRP-HTTP", "condition": "flying"},
                    {"name": "XRP-HTTP", "mode": "manual", "manual": {"forward_scale": True}},
                    {"name": "XRP-HTTP", "mode": "manual", "manual": {"deadband_forward": None}},
                    {"name": "XRP-HTTP", "mode": "manual", "manual": {"deadband_forward": 0.85}},
                    {"name": "XRP-HTTP", "mode": "manual", "manual": {"trim_deg": 45.0}},
                    {"name": "XRP-HTTP", "mode": "manual", "manual": {"lag_ms": 500.0}},
                    {"name": "XRP-HTTP", "mode": "manual", "manual": "not-a-dict"},
                ]
                for payload in bad_payloads:
                    code_bad, _ = await asgi_call("POST", "/api/v1/robots/calibrate", payload)
                    self.assertEqual(code_bad, 400, msg=f"Expected 400 for {payload!r}")

                code_get, st = await asgi_call("GET", "/api/v1/robots/status")
                self.assertEqual(code_get, 200)
                http_row = next(r for r in st["robots"] if r["name"] == "XRP-HTTP")
                self.assertEqual(http_row["calibration_mode"], "manual")
                self.assertAlmostEqual(http_row["manual_calibration"]["forward_scale"], 1.10)
            finally:
                await asgi_call("POST", "/api/v1/robots/remove", {"name": "XRP-HTTP"})

        asyncio.run(scenario())

    def test_robot_name_validation_blocks_path_traversal_and_invalid_chars(self):
        for bad_name in ("../bad", "a/b", r"a\b", "..", "", "TOO-LONG-9", "bad space"):
            with self.assertRaises(CommandError, msg=f"add() should reject {bad_name!r}"):
                self.robots.add(bad_name)
            with self.assertRaises(CommandError, msg=f"_config_path() should reject {bad_name!r}"):
                self.robots._config_path(bad_name)


if __name__ == "__main__":
    unittest.main()
