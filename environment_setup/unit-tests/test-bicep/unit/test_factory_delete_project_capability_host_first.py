"""A Foundry project's capability host is deleted before its account's capability host.

aif-156 (2026-12-05, video 11 Scenario 6, worker run 2816): the project-001 deletion sent its first DELETE to the
account capability host ``accounts/aif24i3cl4ff001dev/capabilityHosts/aif24i3cl4ff001devcaphost`` and ARM answered
400 UserError, because the project capability host ``accounts/.../projects/aif2-p0014i3dev/capabilityHosts/...`` still
existed. Both are capability hosts (phase 0) with no reviewed dependency between them, so they left in id order, and
``.../capabilityhosts/...`` sorts before ``.../projects/...``. A project capability host now precedes every capability
host of its own account; other accounts keep their order.
"""

from .test_factory_deletion_pipeline import row, runtime

ACCOUNT_HOST = "Microsoft.CognitiveServices/accounts/aif24i3cl4ff001dev/capabilityHosts"
PROJECT_HOST = "Microsoft.CognitiveServices/accounts/aif24i3cl4ff001dev/projects/aif2-p0014i3dev/capabilityHosts"
OTHER_ACCOUNT_HOST = "Microsoft.CognitiveServices/accounts/aif24other001dev/capabilityHosts"


def ids(rows):
    return [entry["id"] for entry in rows]


def test_the_project_capability_host_leaves_before_its_account_capability_host():
    module = runtime()
    account = row("aif24i3cl4ff001devcaphost", ACCOUNT_HOST)
    project = row("aif24i3cl4ff001devcaphost", PROJECT_HOST)
    assert account["id"].lower() < project["id"].lower()  # the id order that sent the account host first
    for rows in ([account, project], [project, account]):
        ordered = module.ordered_resources(rows)
        assert ids(ordered) == [project["id"], account["id"]]
        assert ordered[0]["depends_on"] == [account["id"].lower()]


def test_the_teardown_order_keeps_the_project_capability_host_first():
    module = runtime()
    account = row("aif24i3cl4ff001devcaphost", ACCOUNT_HOST)
    project = row("aif24i3cl4ff001devcaphost", PROJECT_HOST)
    ordered = module.teardown_order({"deletion": {"resources": []}}, [account, project])
    assert ids(ordered) == [project["id"], account["id"]]


def test_a_capability_host_of_another_account_gains_no_dependency():
    module = runtime()
    other = row("aif24other001devcaphost", OTHER_ACCOUNT_HOST)
    project = row("aif24i3cl4ff001devcaphost", PROJECT_HOST)
    ordered = module.ordered_resources([other, project])
    assert all(entry["depends_on"] == [] for entry in ordered)
