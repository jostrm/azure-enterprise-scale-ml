"""Approval gate for plans without protected environments: an issue that waits for /approve or /reject.

A GitHub environment with required reviewers is the first choice (the job pauses by itself). Private repositories
on plans without that rule use this gate instead: the job opens one issue with the evidence and polls its comments
until a named approver starts a comment with ``/approve`` or ``/reject``. Approval closes the issue as completed,
rejection fails the job and closes it as not planned, and a timeout fails the job and leaves the issue open.
Needs ``gh`` and a token with ``issues: write`` (GH_TOKEN).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

COMMANDS = {"/approve": "approved", "/reject": "rejected"}


class Rejected(RuntimeError):
    pass


def approvers(value: str) -> list[str]:
    names = [name.strip().lower() for name in value.split(",") if name.strip()]
    if not names:
        raise ValueError("Name at least one approver (GitHub login); nobody is an approver by default")
    return names


def decision(comments: list[dict], allowed: list[str]) -> tuple[str | None, str | None]:
    """The first /approve or /reject that starts a comment of a named approver, as (decision, login)."""
    for comment in comments:
        login = str((comment.get("user") or {}).get("login", ""))
        words = str(comment.get("body", "")).strip().split()
        if login.lower() in allowed and words and words[0] in COMMANDS:
            return COMMANDS[words[0]], login
    return None, None


def gh_api(method: str, path: str, fields: dict | None = None):
    arguments = ["gh", "api", "--method", method, path]
    for key, value in (fields or {}).items():
        arguments += ["-f", f"{key}={value}"]
    result = subprocess.run(arguments, check=True, text=True, capture_output=True, timeout=60)
    return json.loads(result.stdout) if result.stdout.strip() else {}


def wait_for_approval(github, repository: str, *, title: str, body: str, approvers: list[str],
                      timeout_seconds: float, poll_seconds: float, clock=time.monotonic, sleep=time.sleep) -> dict:
    instructions = ("\n\n---\nComment `/approve` to continue or `/reject` to stop. Approvers: "
                    + ", ".join("@" + name for name in approvers) + ".")
    issue = github("POST", f"repos/{repository}/issues", {"title": title, "body": body + instructions})
    number, url = issue["number"], issue.get("html_url", "")
    print(f"Waiting for approval on issue #{number}: {url}", file=sys.stderr)
    deadline = clock() + timeout_seconds
    while True:
        outcome, login = decision(github("GET", f"repos/{repository}/issues/{number}/comments?per_page=100"), approvers)
        if outcome is not None:
            reason = "completed" if outcome == "approved" else "not_planned"
            github("PATCH", f"repos/{repository}/issues/{number}", {"state": "closed", "state_reason": reason})
            if outcome == "rejected":
                raise Rejected(f"Rejected by {login} on issue #{number}")
            return {"decision": "approved", "by": login, "issue": number, "url": url}
        if clock() >= deadline:
            raise TimeoutError(f"No decision on issue #{number} within {timeout_seconds:.0f} s; the issue stays open")
        sleep(poll_seconds)


def write_result(path: Path, result: dict) -> None:
    Path(path).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True, help="OWNER/REPO")
    parser.add_argument("--title", required=True)
    parser.add_argument("--body-file", required=True, type=Path, help="Markdown evidence shown in the issue")
    parser.add_argument("--approvers", required=True, help="Comma-separated GitHub logins")
    parser.add_argument("--timeout-seconds", type=float, default=21600)
    parser.add_argument("--poll-seconds", type=float, default=5)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        result = wait_for_approval(gh_api, args.repository, title=args.title,
                                   body=args.body_file.read_text(encoding="utf-8"), approvers=approvers(args.approvers),
                                   timeout_seconds=args.timeout_seconds, poll_seconds=args.poll_seconds)
    except (Rejected, TimeoutError, ValueError, OSError, subprocess.SubprocessError) as error:
        print(str(error), file=sys.stderr)
        return 1
    if args.output:
        write_result(args.output, result)
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
