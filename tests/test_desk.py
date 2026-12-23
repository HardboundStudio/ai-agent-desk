import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import desk


class Desk(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"AGENT_DESK_DIR": self.dir.name})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.dir.cleanup()

    def saved(self):
        with open(os.path.join(self.dir.name, "desk.json"), encoding="utf-8") as f:
            return json.load(f)

    def later(self, seconds):
        now = time.time() + seconds
        return mock.patch.object(desk.time, "time", lambda: now)

    def run_cli(self, *args, stdin=""):
        return subprocess.run([sys.executable, os.path.join(HERE, "desk.py"), *args], input=stdin,
                              capture_output=True, text=True, env=dict(os.environ))

    def test_one_holder(self):
        self.assertTrue(desk.take("browser", "a")[0])
        ok, message = desk.take("browser", "b")
        self.assertFalse(ok)
        self.assertIn("held by a", message)
        self.assertIn("number 1", message)

    def test_two_things_do_not_block_each_other(self):
        self.assertTrue(desk.take("browser", "a")[0])
        self.assertTrue(desk.take("phone", "b")[0])

    def test_renew_never_shortens(self):
        desk.take("browser", "a", 60)
        desk.take("browser", "a", 1)
        with self.later(50 * 60):
            self.assertFalse(desk.take("browser", "b")[0])

    def test_a_dead_agent_blocks_nobody(self):
        desk.take("browser", "a", 10)
        with self.later(601):
            self.assertTrue(desk.take("browser", "b")[0])

    def test_first_waiter_goes_first(self):
        desk.take("browser", "a")
        desk.take("browser", "b")
        desk.take("browser", "c")
        desk.give("browser", "a")
        self.assertFalse(desk.take("browser", "c")[0])
        self.assertFalse(desk.take("browser", "a")[0])
        self.assertTrue(desk.take("browser", "b")[0])

    def test_a_silent_waiter_loses_its_place(self):
        desk.take("browser", "a", 60)
        desk.take("browser", "b")
        with self.later(desk.PLACE_KEPT + 1):
            desk.take("browser", "c")
            desk.give("browser", "a")
            self.assertTrue(desk.take("browser", "c")[0])

    def test_give_is_only_for_the_holder(self):
        desk.take("browser", "a")
        self.assertFalse(desk.give("browser", "b")[0])
        self.assertFalse(desk.take("browser", "c")[0])

    def test_leaving_the_queue(self):
        desk.take("browser", "a")
        desk.take("browser", "b")
        desk.take("browser", "c")
        self.assertTrue(desk.give("browser", "b")[0])
        desk.give("browser", "a")
        self.assertTrue(desk.take("browser", "c")[0])

    def test_a_broken_file_is_never_a_yes(self):
        for text in ("{", "[]", '{"held": {"browser": {}}, "queue": {}}', '{"held": {}, "queue": {"browser": [1]}}',
                     '{"held": {"browser": {"who": "z", "until": "x"}}, "queue": {}}'):
            with open(os.path.join(self.dir.name, "desk.json"), "w") as f:
                f.write(text)
            r = self.run_cli("take", "browser", "--who", "a")
            self.assertEqual(r.returncode, 2, text)
            self.assertIn("cannot be read", r.stderr)

    def test_many_at_once_one_winner(self):
        wins = []
        def ask(n):
            if self.run_cli("take", "browser", "--who", "agent %d" % n).returncode == 0:
                wins.append(n)
        threads = [threading.Thread(target=ask, args=(n,)) for n in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(len(wins), 1)
        self.assertEqual(len(self.saved()["queue"]["browser"]), 7)

    def test_exit_codes(self):
        self.assertEqual(self.run_cli("take", "browser", "--who", "a").returncode, 0)
        self.assertEqual(self.run_cli("take", "Browser", "--who", "b").returncode, 1)
        for bad in (["take", "../x", "--who", "a"], ["take", "x", "--who", " "], ["take", "x"], [],
                    ["take", "x", "--who", "a", "--minutes", "0"], ["take", "x", "--who", "a", "--wait", "-1"]):
            self.assertEqual(self.run_cli(*bad).returncode, 2, bad)

    def test_wait_gets_it_when_it_frees(self):
        desk.take("browser", "a")
        timer = threading.Timer(0.5, desk.give, ("browser", "a"))
        timer.start()
        self.assertEqual(self.run_cli("take", "browser", "--who", "b", "--wait", "15").returncode, 0)
        timer.join()

    def test_hook(self):
        one, two = json.dumps({"session_id": "11111111-a"}), json.dumps({"session_id": "22222222-b"})
        self.assertEqual(self.run_cli("hook", "browser", stdin=one).returncode, 0)
        self.assertEqual(self.run_cli("hook", "browser", stdin=one).returncode, 0)
        r = self.run_cli("hook", "browser", stdin=two)
        self.assertEqual(r.returncode, 2)
        self.assertIn("held by session 11111111-a", r.stderr)
        self.assertEqual(self.run_cli("hook", "browser", stdin="nonsense").returncode, 2)

    def test_a_helper_is_not_its_parent(self):
        parent, helper = {"session_id": "s1"}, {"session_id": "s1", "agent_id": "h1"}
        self.assertEqual(self.run_cli("hook", "browser", stdin=json.dumps(parent)).returncode, 0)
        self.assertEqual(self.run_cli("hook", "browser", stdin=json.dumps(helper)).returncode, 2)

    def test_the_clock_moved_back(self):
        with self.later(86400):
            desk.take("browser", "a")
            desk.take("browser", "b")
        self.assertTrue(desk.take("browser", "c")[0])

    def test_one_desk_for_every_folder(self):
        with mock.patch.dict(os.environ, {"AGENT_DESK_DIR": "desk"}):
            r = self.run_cli("take", "browser", "--who", "a")
        self.assertEqual(r.returncode, 2)
        self.assertIn("full path", r.stderr)
        with mock.patch.dict(os.environ, {"AGENT_DESK_DIR": os.path.join("~", "desk")}):
            self.assertEqual(desk.folder(), os.path.join(os.path.expanduser("~"), "desk"))

    def test_names_in_any_script(self):
        self.assertEqual(self.run_cli("take", "browser", "--who", "\u0639\u0644\u06cc").returncode, 0)
        self.assertEqual(self.run_cli("status").returncode, 0)
        self.assertEqual(self.run_cli("take", "browser", "--who", "b").returncode, 1)

    def test_status(self):
        self.assertEqual(desk.status(), "nothing is held")
        desk.take("browser", "a")
        desk.take("browser", "b")
        self.assertRegex(desk.status(), r"^browser: a until \d\d:\d\d; waiting: b$")


if __name__ == "__main__":
    unittest.main()
