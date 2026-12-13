import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import monitor as m


class Decisions(unittest.TestCase):
    def setUp(self):
        self.s = m.State()

    def bad(self, now):
        return m.decide(self.s, False, now)

    def test_normal(self):
        self.assertEqual(m.decide(self.s, True, 0), "")
        self.assertEqual(self.s, m.State())

    def test_single_failure(self):
        self.assertEqual(self.bad(0), "SUSPECT")
        self.assertEqual(m.decide(self.s, True, 3), "TRANSIENT")
        self.assertEqual(self.s, m.State())

    def test_limit_and_delays(self):
        events = [self.bad(t) for t in (0, 3, 6, 9, 18, 21, 30, 33, 99)]
        self.assertEqual(events, ["SUSPECT", "ATTEMPT", "", "ATTEMPT", "",
                                  "ATTEMPT", "", "LIMIT", ""])
        self.assertEqual(self.s.attempts, 3)

    def test_two_successes_needed(self):
        self.bad(0)
        self.bad(3)
        self.assertEqual(m.decide(self.s, True, 6), "CONFIRM")
        self.assertEqual(self.bad(9), "ATTEMPT")
        self.assertEqual(m.decide(self.s, True, 12), "CONFIRM")
        self.assertEqual(m.decide(self.s, True, 15), "RECOVERED")

    def test_block_survives_reload(self):
        for t in (0, 3, 9, 21, 33):
            self.bad(t)
        with tempfile.TemporaryDirectory() as tmp, patch.object(m, "STATE", Path(tmp) / "s.json"):
            m.save(self.s)
            self.s = m.load()
            self.assertEqual(self.s.phase, "BLOCKED")
            self.assertEqual(self.bad(999), "")
            self.assertEqual(self.s.attempts, 3)

    def test_tick_records_failure_then_recovery(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(m, "STATE", Path(tmp) / "s.json"), \
                patch.object(m, "record") as log, patch.object(m, "restore") as restore, \
                patch.object(m, "probe", side_effect=[(False, "503")] * 2 + [(True, "200")] * 2):
            for _ in range(4):
                m.tick()
            restore.assert_called_once()
            self.assertEqual([x.args[1] for x in log.call_args_list],
                             ["SUSPECT", "OPEN", "ATTEMPT", "CONFIRM", "RECOVERED"])
            self.assertEqual(m.load(), m.State())

    def test_other_container_protected(self):
        data = {"HostConfig": {}, "Name": "/stock07", "Config": {"Labels": {}}}
        with patch.object(m, "docker", return_value=json.dumps([data])) as cli:
            with self.assertRaises(RuntimeError):
                m.target()
            cli.assert_called_once_with("container", "inspect", "stock07")

    def test_docker_timeout_logged(self):
        with patch.object(m, "target", side_effect=subprocess.TimeoutExpired("docker", 15)), \
                patch.object(m, "record") as log:
            m.restore(self.s)
            self.assertEqual(log.call_args.args[1], "ERROR")

    def test_unrelated_http_200(self):
        with patch.object(m, "HTTPConnection") as conn:
            response = conn.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"status":"ok"}'
            self.assertEqual(m.probe(), (False, "wrong_payload"))

    def test_invalid_json(self):
        with patch.object(m, "HTTPConnection") as conn:
            response = conn.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{bad'
            self.assertEqual(m.probe(), (False, "JSONDecodeError"))
