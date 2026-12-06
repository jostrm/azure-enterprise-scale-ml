import importlib.util
import json
from pathlib import Path
import unittest

SPEC = importlib.util.spec_from_file_location("approval_gate", Path(__file__).parents[1] / "scripts" / "approval_gate.py")
gate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gate)


def comment(login, body, association="OWNER"):
    return {"user": {"login": login}, "body": body, "author_association": association}


class FakeGitHub:
    """Records gh api calls; comments are served one poll at a time."""

    def __init__(self, polls=()):
        self.calls, self.polls = [], list(polls)

    def __call__(self, method, path, fields=None):
        self.calls.append((method, path, fields))
        if method == "POST" and path.endswith("/issues"):
            return {"number": 7, "html_url": "https://github.com/acme/consumer/issues/7"}
        if method == "GET" and path.endswith("/comments?per_page=100"):
            return self.polls.pop(0) if len(self.polls) > 1 else self.polls[0]
        return {}


class DecisionTests(unittest.TestCase):
    def test_only_a_named_approver_decides_and_the_first_decision_counts(self):
        comments = [comment("visitor", "/approve", "NONE"), comment("ada", "looks fine"),
                    comment("ada", "  /approve promote it"), comment("ada", "/reject")]
        self.assertEqual(gate.decision(comments, ["ada"]), ("approved", "ada"))
        self.assertEqual(gate.decision(comments[:2], ["ada"]), (None, None))
        self.assertEqual(gate.decision([comment("Ada", "/reject too risky")], ["ada"]), ("rejected", "Ada"))

    def test_a_command_must_start_the_comment(self):
        self.assertEqual(gate.decision([comment("ada", "please do not /approve yet")], ["ada"]), (None, None))
        self.assertEqual(gate.decision([comment("ada", "/approved")], ["ada"]), (None, None))

    def test_approvers_are_required(self):
        with self.assertRaises(ValueError):
            gate.approvers(" , ")
        self.assertEqual(gate.approvers("Ada, grace"), ["ada", "grace"])


class GateTests(unittest.TestCase):
    def run_gate(self, polls, ticks):
        github = FakeGitHub(polls)
        clock = iter(ticks)
        result = gate.wait_for_approval(
            github, "acme/consumer", title="Promote M05_air_passengers:3 to prod", body="evidence",
            approvers=["ada"], timeout_seconds=60, poll_seconds=5, clock=lambda: next(clock), sleep=lambda _: None)
        return github, result

    def test_the_gate_opens_one_issue_waits_and_closes_it_on_approval(self):
        github, result = self.run_gate([[], [comment("ada", "/approve")]], [0, 0, 5, 10])
        self.assertEqual(result, {"decision": "approved", "by": "ada", "issue": 7,
                                  "url": "https://github.com/acme/consumer/issues/7"})
        posts = [call for call in github.calls if call[0] == "POST" and call[1].endswith("/issues")]
        self.assertEqual(len(posts), 1)
        self.assertIn("/approve", posts[0][2]["body"])
        self.assertIn("ada", posts[0][2]["body"])
        self.assertEqual(github.calls[-1], ("PATCH", "repos/acme/consumer/issues/7",
                                            {"state": "closed", "state_reason": "completed"}))

    def test_a_rejection_fails_and_closes_the_issue_as_not_planned(self):
        github = FakeGitHub([[comment("ada", "/reject")]])
        clock = iter([0, 0, 5])
        with self.assertRaises(gate.Rejected):
            gate.wait_for_approval(github, "acme/consumer", title="t", body="b", approvers=["ada"],
                                   timeout_seconds=60, poll_seconds=5, clock=lambda: next(clock), sleep=lambda _: None)
        self.assertEqual(github.calls[-1][2], {"state": "closed", "state_reason": "not_planned"})

    def test_no_answer_in_time_fails_and_leaves_the_issue_open(self):
        github = FakeGitHub([[]])
        clock = iter([0, 0, 30, 61])
        with self.assertRaises(TimeoutError):
            gate.wait_for_approval(github, "acme/consumer", title="t", body="b", approvers=["ada"],
                                   timeout_seconds=60, poll_seconds=5, clock=lambda: next(clock), sleep=lambda _: None)
        self.assertFalse([call for call in github.calls if call[0] == "PATCH"])

    def test_the_result_is_written_for_the_workflow(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "approval.json"
            gate.write_result(path, {"decision": "approved", "by": "ada", "issue": 7, "url": "u"})
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["by"], "ada")


if __name__ == "__main__":
    unittest.main()
