import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from app import canonical, create_app, response_message, sign  # noqa: E402

SECRET = "ab" * 32


def iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        dev = os.path.join(self.tmp.name, "devices.json")
        with open(dev, "w") as fh:
            json.dump({"guard-01": SECRET}, fh)
        self.now = 1_800_000_000.0
        self.pushes = []
        self.app = create_app(db_path=os.path.join(self.tmp.name, "t.db"), devices_path=dev,
                              password="pw-for-tests", ntfy_topic="testtopic",
                              clock=lambda: self.now, secret_key="k",
                              push=lambda url, title, msg, prio, tags: self.pushes.append((title, msg)),
                              silence_s=300, renotify_s=900, rate_per_min=1000)
        self.c = self.app.test_client()
        self.seq = 0

    def tearDown(self):
        self.tmp.cleanup()

    def reading(self, temp=24.5, alert=False, buffered=False, ts=None, seq=None, key=SECRET):
        self.seq += 1
        r = {"device_id": "guard-01", "seq": seq if seq is not None else self.seq,
             "ts": ts or iso(self.now), "temp_c": temp, "threshold_c": 30.0,
             "alert": alert, "buffered": buffered, "fw": "0.4.0"}
        r["sig"] = sign(key, canonical(r))
        return r

    def post(self, r):
        return self.c.post("/ingest", json=r)

    def login(self):
        self.c.post("/login", data={"password": "pw-for-tests"})
        with self.c.session_transaction() as s:
            return s["csrf"]


class IngestTests(Base):
    def test_valid_reading_accepted_and_response_signed(self):
        r = self.reading()
        resp = self.post(r)
        self.assertEqual(resp.status_code, 200)
        j = resp.get_json()
        self.assertEqual(j["sig"], sign(SECRET, response_message("guard-01", r["seq"], j["threshold_c"])))

    def test_wrong_key_rejected(self):
        self.assertEqual(self.post(self.reading(key="00" * 32)).status_code, 401)

    def test_tampered_temperature_rejected(self):
        r = self.reading(temp=24.5)
        r["temp_c"] = 10.0
        self.assertEqual(self.post(r).status_code, 401)

    def test_unknown_device_gets_same_answer_as_bad_signature(self):
        r = self.reading()
        r["device_id"] = "evil"
        self.assertEqual(self.post(r).status_code, 401)

    def test_replay_rejected(self):
        r = self.reading()
        self.assertEqual(self.post(r).status_code, 200)
        self.assertEqual(self.post(r).status_code, 409)
        old = self.reading(seq=r["seq"] - 1)
        self.assertEqual(self.post(old).status_code, 409)

    def test_malformed_rejected(self):
        self.assertEqual(self.c.post("/ingest", data="not json").status_code, 400)
        r = self.reading()
        r["temp_c"] = "hot"
        self.assertEqual(self.post(r).status_code, 400)
        r = self.reading(temp=500)
        self.assertEqual(self.post(r).status_code, 400)

    def test_stale_live_reading_rejected_but_buffered_old_accepted(self):
        self.assertEqual(self.post(self.reading(ts=iso(self.now - 3600))).status_code, 400)
        old = self.reading(buffered=True, ts=iso(self.now - 3600))
        self.assertEqual(self.post(old).status_code, 200)

    def test_every_request_is_logged_with_reason(self):
        self.post(self.reading(key="00" * 32))
        self.post(self.reading())
        rows = sqlite3.connect(self.app.ctx.db_path).execute("SELECT result, reason FROM request_log").fetchall()
        self.assertIn(("rejected", "bad signature"), rows)
        self.assertIn(("accepted", "live"), rows)

    def test_audit_tables_are_append_only(self):
        self.post(self.reading())
        db = sqlite3.connect(self.app.ctx.db_path)
        with self.assertRaises(sqlite3.DatabaseError):
            db.execute("DELETE FROM request_log")
        with self.assertRaises(sqlite3.DatabaseError):
            db.execute("UPDATE request_log SET result='x'")

    def test_rate_limit(self):
        app = create_app(db_path=os.path.join(self.tmp.name, "r.db"), devices_path=None,
                         password="p", clock=lambda: self.now, rate_per_min=3, secret_key="k")
        c = app.test_client()
        codes = [c.post("/ingest", json={}).status_code for _ in range(5)]
        self.assertEqual(codes, [400, 400, 400, 429, 429])


class AlertTests(Base):
    def test_overheat_pushes_once_then_renotifies_after_interval(self):
        self.post(self.reading(temp=31, alert=True))
        self.post(self.reading(temp=31.5, alert=True))
        self.assertEqual(len([p for p in self.pushes if p[0] == "Overheat warning"]), 1)
        self.now += 901
        self.post(self.reading(temp=32, alert=True))
        self.assertEqual(len([p for p in self.pushes if p[0] == "Overheat warning"]), 2)

    def test_cleared_push_when_back_to_normal(self):
        self.post(self.reading(temp=31, alert=True))
        self.post(self.reading(temp=26, alert=False))
        self.assertIn("Temperature back to normal", [p[0] for p in self.pushes])

    def test_normal_reading_sends_nothing(self):
        self.post(self.reading(temp=24))
        self.assertEqual(self.pushes, [])

    def test_buffered_reading_does_not_alert(self):
        self.post(self.reading(temp=40, alert=True, buffered=True, ts=iso(self.now - 600)))
        self.assertEqual(self.pushes, [])

    def test_silence_alert_fires_once_and_recovery_notifies(self):
        self.post(self.reading())
        self.now += 200
        self.assertEqual(self.app.check_silence(), [])
        self.now += 150
        self.assertEqual(self.app.check_silence(), ["guard-01"])
        self.assertEqual(self.app.check_silence(), [])
        self.now += 10
        self.post(self.reading())
        titles = [p[0] for p in self.pushes]
        self.assertEqual(titles.count("Guard stopped reporting"), 1)
        self.assertIn("Guard back online", titles)


class DashboardTests(Base):
    def test_pages_and_api_require_login(self):
        self.assertEqual(self.c.get("/").status_code, 302)
        self.assertEqual(self.c.get("/api/state").status_code, 401)
        self.assertEqual(self.c.post("/api/threshold", json={"threshold_c": 25}).status_code, 401)

    def test_wrong_password_and_lockout(self):
        for _ in range(5):
            self.assertIn(b"Wrong password", self.c.post("/login", data={"password": "nope"}).data)
        self.assertIn(b"Too many", self.c.post("/login", data={"password": "pw-for-tests"}).data)

    def test_state_reflects_reading(self):
        self.post(self.reading(temp=27.3))
        self.login()
        s = self.c.get("/api/state").get_json()
        self.assertEqual(s["temp_c"], 27.3)
        self.assertTrue(s["online"])
        self.assertEqual(len(self.c.get("/api/readings").get_json()["points"]), 1)
        self.assertEqual(self.c.get("/").status_code, 200)

    def test_threshold_needs_csrf_and_range_and_reaches_device(self):
        csrf = self.login()
        self.assertEqual(self.c.post("/api/threshold", json={"threshold_c": 25}).status_code, 403)
        h = {"X-CSRF-Token": csrf}
        self.assertEqual(self.c.post("/api/threshold", json={"threshold_c": 99}, headers=h).status_code, 400)
        self.assertEqual(self.c.post("/api/threshold", json={"threshold_c": 27.5}, headers=h).status_code, 200)
        self.assertEqual(self.post(self.reading()).get_json()["threshold_c"], 27.5)

    def test_state_before_any_data(self):
        self.login()
        self.assertFalse(self.c.get("/api/state").get_json()["has_data"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
