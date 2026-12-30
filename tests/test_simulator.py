import re
import unittest
from support import load_script_module

demo = load_script_module("Scripts/dashboard_simulator.py", "demo")
dashboard = load_script_module("Scripts/dashboard.py", "live")


class SimulatorTests(unittest.TestCase):
    def test_dashboard_and_simulator_serve_the_brand_icon(self):
        for app in (dashboard.app, demo.create_app()):
            with self.subTest(app=app.name):
                client = app.test_client()
                self.assertIn(b'rel="icon" href="/static/railwave-pi.ico"', client.get("/").data)
                with client.get("/static/railwave-pi.ico") as icon:
                    self.assertEqual(icon.status_code, 200)
                    self.assertTrue(icon.data.startswith(b"\x00\x00\x01\x00"))

    def test_controls_only_in_demo(self):
        live = dashboard.app.test_client()
        self.assertNotIn(b"/simulate", live.get("/").data)
        self.assertEqual(live.post("/simulate").status_code, 404)
        client = demo.create_app().test_client()
        self.assertEqual(client.post("/simulate", data={"fault": "heat"}).status_code, 400)
        token = re.search(rb'name="token" value="([^"]+)"', client.get("/").data)[1].decode()
        for fault in demo.FAULTS:
            self.assertEqual(client.post("/simulate", data=dict(fault=fault, token=token)).status_code, 303)
            d = client.get("/api/overview").get_json()
            self.assertEqual(d["overall"] == "ok", fault in ("healthy", "reboot"))
            if fault == "wifi":
                self.assertFalse(d["rclone"]["reachable"])
                self.assertEqual(d["reliability"]["stream"]["state"], "disconnected")
            if fault == "reboot":
                self.assertLess(d["runtime"]["uptime_seconds"], 5)

    def test_traffic_modes_and_cloud_backlog(self):
        now = 1800000000
        for mode in ("quiet", "busy"):
            sim = demo.Simulator(1, now, mode)
            self.assertEqual(sim.status(now)["channels"][0]["recent_recordings"]["count"] == 0, mode == "quiet")
            sim.change("cloud", now)
            self.assertGreater(sim.status(now + 3600)["storage"]["pending_recordings"]["count"], 45)
            sim.change("healthy", now + 3601)
            self.assertGreater(sim.readings(now + 3610, 2)[0][0]["metrics"]["pending_recordings"][0], 45)
            self.assertTrue(sim.status(now + 3610)["rclone"]["reachable"])

    def test_deterministic_activity_and_recovery(self):
        now = 1800000000
        for n in range(1, 5):
            sim = demo.Simulator(n, now)
            rows, _ = sim.readings(now, 720)
            self.assertEqual(len(rows), 720)
            self.assertEqual(len(sim.status(now)["channels"]), n)
            self.assertEqual(rows[-24:], sim.readings(now, 24)[0])
            sim.change("sdr", now)
            sim.change("healthy", now + 86400)
            rows, _ = sim.readings(now + 86400, 25)
            self.assertEqual(sum(sum(row["saves"].values()) for row in rows[:-1]), 0)
            self.assertGreater(sum(sum(row["saves"].values()) for row in sim.readings(now + 172800, 24)[0]), 0)
