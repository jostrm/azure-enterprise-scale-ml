"""Real registered filesystem fixtures; fake cloud transport, never cloud commands."""

import copy
import base64
import importlib.util
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import threading
from urllib.error import HTTPError
from urllib.parse import unquote, urlsplit, parse_qs
from types import SimpleNamespace
from uuid import uuid4

import pytest


ROOT = Path(__file__).resolve().parents[4]
LIB = ROOT / "bootstrap" / "lib"
sys.path.insert(0, str(LIB))
SPEC = importlib.util.spec_from_file_location("registered_prerequisites", LIB / "registered_prerequisites.py")
core = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(core)
REAL_SUBPROCESS_RUN = subprocess.run
TENANT = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
SUB = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
EXTERNAL = "cccccccc-cccc-cccc-cccc-cccccccccccc"
FACTORY = "11111111-1111-1111-1111-111111111111"
SCALE = "22222222-2222-2222-2222-222222222222"
GROUP = "33333333-3333-3333-3333-333333333333"
MEMBER = "44444444-4444-4444-4444-444444444444"
OWNED = f"/subscriptions/{SUB}/resourcegroups/common"
ACCOUNT = OWNED + "/providers/microsoft.storage/storageaccounts/canonicalcommonlake"
VAULT = OWNED + "/providers/microsoft.keyvault/vaults/seed-reviewed"
COMMON_VNET = OWNED + "/providers/microsoft.network/virtualnetworks/common-vnet"
HUB_RG = f"/subscriptions/{EXTERNAL}/resourcegroups/shared-hub"
HUB = HUB_RG + "/providers/microsoft.network/virtualnetworks/hub-reviewed"


@pytest.fixture(autouse=True)
def no_live(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("LIVE COMMANDS/HTTP/SLEEP FORBIDDEN")
    monkeypatch.setattr(core.enrollment.subprocess, "run", fail)
    monkeypatch.setattr(core.enrollment, "build_opener", fail)
    monkeypatch.setattr(core.time, "sleep", fail)


@pytest.fixture
def graph_transport(monkeypatch):
    state = SimpleNamespace(now=2000000000, expiry=2000003600, claims={}, omit=set(),
                            commands=[], calls=[], issued=[], status=200, fail_cli=False, cli_delay=0,
                            error_body=b"{}", error_headers={})
    monkeypatch.setattr(core.time, "time", lambda: state.now)

    def run(argv, **kwargs):
        state.commands.append(argv)
        assert argv[1:3] == ["account", "get-access-token"] and kwargs["shell"] is False
        assert argv[argv.index("--subscription") + 1] == SUB
        assert not any(arg in argv for arg in ("login", "set", "--tenant"))
        claims = {"tid": TENANT, "oid": MEMBER, "aud": argv[argv.index("--resource") + 1],
                  "exp": state.expiry} | state.claims
        for key in state.omit:
            claims.pop(key, None)
        token = "header." + base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
        token += ".secret-must-not-leak"
        state.issued.append(token)
        state.now += state.cli_delay
        return SimpleNamespace(returncode=1 if state.fail_cli else 0,
                               stdout=core.canonical({"accessToken": token}), stderr=b"secret-must-not-leak")

    def open_request(request, **kwargs):
        state.calls.append(request)
        assert kwargs["timeout"] == core.GRAPH_REQUEST_TIMEOUT_SECONDS == 180
        if state.status == 401:
            raise HTTPError(request.full_url, 401, "Unauthorized", state.error_headers, io.BytesIO(state.error_body))
        response = io.BytesIO(b"{}")
        response.status = state.status
        response.headers = {}
        return response

    state.cloud = core.Cloud({"tenant_id": TENANT, "subscription_id": SUB}, {},
                             command_runner=run, opener=SimpleNamespace(open=open_request))
    return state


def test_graph_token_uses_canonical_cli_resource_after_interactive_login(graph_transport):
    state = graph_transport
    state.cloud.graph("GET", "groups")
    command = state.commands[0]
    assert command[command.index("--resource") + 1] == "https://graph.microsoft.com"
    assert command[command.index("--subscription") + 1] == SUB
    assert len(state.commands) == 1 and len(state.calls) == 1


def test_graph_does_not_reuse_the_trailing_slash_cli_cache_entry(graph_transport):
    state = graph_transport
    original = state.cloud.command_runner

    def separate_cache_entries(argv, **kwargs):
        state.status = 401 if argv[argv.index("--resource") + 1].endswith("/") else 200
        return original(argv, **kwargs)

    state.cloud.command_runner = separate_cache_entries
    state.cloud.graph("GET", "groups")
    assert len(state.commands) == 1 and len(state.calls) == 1


def test_canonical_graph_resource_still_propagates_401_when_the_cli_returns_the_same_token(graph_transport):
    # aif-150 (2026-11-06): a 401 asks the CLI once more, but the same rejected token is never sent again.
    state = graph_transport
    state.status = 401
    with pytest.raises(core.PrerequisiteError, match="graph-request-failed-401"):
        state.cloud.graph("GET", "groups")
    assert all(command[command.index("--resource") + 1] == "https://graph.microsoft.com" for command in state.commands)
    assert len(state.commands) == 2 and len(state.calls) == 1


def _rotating_tokens(state, statuses):
    """Each CLI call issues a new token (a refreshed session); each Graph call answers the next status."""
    original_runner = state.cloud.command_runner

    def runner(argv, **kwargs):
        state.claims = {"uti": str(len(state.issued))}
        return original_runner(argv, **kwargs)

    state.cloud.command_runner = runner
    answers = iter(statuses)
    original_open = state.cloud.opener.open

    def open_request(request, **kwargs):
        state.status = next(answers)
        return original_open(request, **kwargs)

    state.cloud.opener = SimpleNamespace(open=open_request)


def test_a_graph_read_401_retries_once_with_the_refreshed_cli_token(graph_transport):
    # aif-150 (2026-11-06): the privileged prerequisite preflight stopped on graph-request-failed-401 while the CLI
    # already held a newer Graph token. A read is sent once more with the refreshed token.
    state = graph_transport
    _rotating_tokens(state, [401, 200])
    state.cloud.graph("GET", "groups")
    assert len(state.commands) == 2 and len(state.calls) == 2
    first, second = (call.get_header("Authorization") for call in state.calls)
    assert first != second and second == "Bearer " + state.issued[-1]


def test_a_graph_write_401_is_never_retried_even_with_a_new_token(graph_transport):
    state = graph_transport
    state.cloud.read_only = False
    _rotating_tokens(state, [401, 200])
    with pytest.raises(core.PrerequisiteError, match="graph-request-failed-401"):
        state.cloud.graph("POST", "groups", {"displayName": "reviewed"})
    assert len(state.commands) == 1 and len(state.calls) == 1


def test_a_second_graph_401_propagates_after_exactly_one_retry(graph_transport):
    state = graph_transport
    _rotating_tokens(state, [401, 401, 200])
    with pytest.raises(core.PrerequisiteError, match="graph-request-failed-401"):
        state.cloud.graph("GET", "groups")
    assert len(state.commands) == 2 and len(state.calls) == 2


@pytest.mark.parametrize("status", [403, 404, 500])
def test_other_graph_failures_are_not_retried(graph_transport, status):
    state = graph_transport
    _rotating_tokens(state, [status, 200])
    with pytest.raises(core.PrerequisiteError, match="graph-request-failed-" + str(status)):
        state.cloud.graph("GET", "groups")
    assert len(state.commands) == 1 and len(state.calls) == 1


@pytest.mark.parametrize("elapsed", [3359, 3360, 3599, 3601])
@pytest.mark.parametrize("audience", [core.GRAPH, "00000003-0000-0000-c000-000000000000"])
def test_graph_token_cache_refreshes_before_each_request(graph_transport, elapsed, audience):
    state = graph_transport
    cloud = state.cloud
    cloud.token(core.enrollment.ARM + "/")
    state.claims = {"aud": audience}
    cloud.graph("GET", "groups")
    original = state.calls[-1].get_header("Authorization")
    state.now += elapsed
    state.expiry = state.now + 3600
    cloud.read_only = False
    cloud.graph("POST", "groups", {"displayName": "reviewed"})
    assert len(state.issued) == 2 + (elapsed >= 3600 - core.enrollment.TOKEN_MIN_REMAINING_SECONDS)
    assert (state.calls[-1].get_header("Authorization") != original) == (elapsed >= 3600 - core.enrollment.TOKEN_MIN_REMAINING_SECONDS)
    assert len(state.calls) == 2 and state.calls[-1].method == "POST"
    assert cloud.operator_id == MEMBER
    cloud.graph("GET", "groups")
    assert len(state.issued) == 2 + (elapsed >= 3600 - core.enrollment.TOKEN_MIN_REMAINING_SECONDS)
    assert all(not any("header." in arg or "secret-must-not-leak" in arg for arg in argv)
               for argv in state.commands)


@pytest.mark.parametrize("claims,omit", [
    ({"exp": 1}, set()), ({"exp": 2000003600}, set()),
    ({"exp": None}, set()), ({"exp": True}, set()), ({"exp": "4102444800"}, set()),
    ({"exp": float("inf")}, set()), ({"exp": float("nan")}, set()), ({}, {"exp"}),
    ({"nbf": 2000008000}, set()), ({"nbf": None}, set()), ({"nbf": True}, set()),
    ({"nbf": "0"}, set()), ({"nbf": -1}, set()), ({"nbf": float("-inf")}, set()),
    ({"tid": EXTERNAL}, set()), ({}, {"tid"}), ({"oid": GROUP}, set()),
    ({"oid": "bad-id"}, set()), ({}, {"oid"}),
    ({"aud": core.enrollment.ARM}, set()), ({"aud": []}, set()), ({}, {"aud"}),
])
def test_graph_refresh_rejects_bad_claims_before_mutating_http(graph_transport, claims, omit, capsys):
    state = graph_transport
    cloud = state.cloud
    cloud.token(core.enrollment.ARM + "/")
    cloud.graph("GET", "groups")
    before = copy.deepcopy(cloud.tokens)
    state.now += 3480
    state.expiry = state.now + 3600
    state.claims, state.omit = claims, omit
    cloud.read_only = False
    with pytest.raises(core.PrerequisiteError) as captured:
        cloud.graph("POST", "groups", {"displayName": "reviewed"})
    assert len(state.issued) == 3 and len(state.calls) == 1
    assert cloud.tokens == before and cloud.operator_id == MEMBER
    output = capsys.readouterr()
    assert "secret-must-not-leak" not in str(captured.value) + output.out + output.err


@pytest.mark.parametrize("arm_first", [False, True])
def test_graph_operator_identity_cannot_change_even_without_prior_arm_token(graph_transport, arm_first):
    state = graph_transport
    cloud = state.cloud
    if arm_first:
        cloud.token(core.enrollment.ARM + "/")
    else:
        cloud.graph("GET", "groups")
        state.now += 3601
        state.expiry = state.now + 3600
    before = copy.deepcopy(cloud.tokens)
    state.claims = {"oid": GROUP}
    with pytest.raises(core.PrerequisiteError, match="graph-token-operator-mismatch"):
        cloud.graph("GET", "groups")
    assert len(state.calls) == (0 if arm_first else 1)
    assert cloud.tokens == before and cloud.operator_id == (MEMBER if arm_first else None)


def test_arm_operator_must_match_existing_graph_identity(graph_transport):
    state = graph_transport
    state.cloud.graph("GET", "groups")
    state.claims = {"oid": GROUP}
    with pytest.raises(core.enrollment.EnrollmentError, match="token-operator-mismatch"):
        state.cloud.http("GET", core.enrollment.ARM + OWNED, core.enrollment.ARM + "/")
    assert len(state.calls) == 1 and state.cloud.operator_id is None


def test_graph_cached_identity_is_checked_against_operator_on_every_use(graph_transport):
    state = graph_transport
    state.cloud.graph("GET", "groups")
    state.cloud.operator_id = GROUP
    with pytest.raises(core.PrerequisiteError, match="graph-token-operator-mismatch"):
        state.cloud.graph("GET", "groups")
    assert len(state.calls) == 1 and len(state.issued) == 1 and state.cloud.operator_id == GROUP


def test_graph_refresh_cli_failure_never_falls_back_to_expired_cache(graph_transport):
    state = graph_transport
    state.cloud.graph("GET", "groups")
    state.now += 3601
    state.fail_cli = True
    with pytest.raises(core.PrerequisiteError, match="graph-authenticated-cli-command-failed"):
        state.cloud.graph("GET", "groups")
    assert len(state.calls) == 1 and len(state.issued) == 2


def test_graph_lifetime_budget_is_checked_after_cli_returns(graph_transport):
    state = graph_transport
    state.expiry = state.now + 200
    state.cli_delay = 90
    with pytest.raises(core.PrerequisiteError, match="graph-token-tenant-or-lifetime-mismatch"):
        state.cloud.graph("GET", "groups")
    assert not state.calls and not state.cloud.tokens


def test_expired_graph_token_does_not_bypass_read_only_guard(graph_transport):
    state = graph_transport
    state.cloud.graph("GET", "groups")
    state.now += 3601
    with pytest.raises(core.PrerequisiteError, match="unreviewed-graph-write"):
        state.cloud.graph("POST", "groups", {"displayName": "reviewed"})
    assert len(state.calls) == 1 and len(state.issued) == 1


def test_refreshed_graph_post_is_never_retried_on_401(graph_transport):
    state = graph_transport
    state.cloud.graph("GET", "groups")
    state.now += 3601
    state.expiry = state.now + 3600
    state.status = 401
    state.cloud.read_only = False
    with pytest.raises(core.PrerequisiteError, match="graph-request-failed-401"):
        state.cloud.graph("POST", "groups", {"displayName": "reviewed"})
    assert len(state.calls) == 2 and len(state.issued) == 2
    assert state.calls[-1].get_header("Authorization") == "Bearer " + state.issued[-1]


class Runtime:
    def __init__(self, group_exists=True):
        self.read_only = True
        self.serialized_provisioning = False
        self.resources = {
            OWNED: {"id": OWNED, "location": "swedencentral", "tags": {
                "aifactory.factory_id": FACTORY, "aifactory.scaleset_id": SCALE}},
            ACCOUNT: {"id": ACCOUNT, "properties": {"isHnsEnabled": True, "publicNetworkAccess": "Disabled"}},
            ACCOUNT + "/blobservices/default/containers/factorymeta": {"properties": {"publicAccess": "None"}},
            COMMON_VNET: {"id": COMMON_VNET, "location": "swedencentral",
                          "properties": {"addressSpace": {"addressPrefixes": ["172.16.0.0/20"]}}},
        }
        self.groups = {GROUP: {"id": GROUP, "displayName": "factory team", "securityEnabled": True,
                               "mailEnabled": False}} if group_exists else {}
        self.members = {GROUP: [MEMBER]} if group_exists else {}
        self.writes = []
        self.blobs = {}
        self.leases = {}
        self.fail_write = None
        self.fail_read = None
        self.on_acquire = None

    def arm(self, method, identifier, api, data=None, headers=None, allowed=(200,)):
        identifier = identifier.lower()
        if method == "GET":
            if self.fail_read:
                raise core.PrerequisiteError(self.fail_read)
            if len(identifier.split("/")) == 5 and "/providers/" in identifier and identifier not in self.resources:
                return 200, {}, {"id": identifier, "registrationState": "Registered"}
            return (200, {}, copy.deepcopy(self.resources[identifier])) if identifier in self.resources else (404, {}, None)
        assert not self.read_only and self.serialized_provisioning
        self.writes.append(("arm", method, identifier, copy.deepcopy(data)))
        if self.fail_write and self.fail_write(identifier):
            raise core.PrerequisiteError("remote-request-uncertain")
        if method == "POST" and identifier.endswith("/register"):
            self.resources[identifier.removesuffix("/register")]["registrationState"] = "Registered"
            return 200, {}, copy.deepcopy(self.resources[identifier.removesuffix("/register")])
        body = copy.deepcopy(data)
        body["id"] = identifier
        body.setdefault("properties", {})["provisioningState"] = "Succeeded"
        if "/virtualnetworks/" in identifier and "/subnets/" in identifier:
            body["name"] = identifier.rsplit("/", 1)[1]
            parent_id = identifier.rsplit("/subnets/", 1)[0]
            parent = self.resources.get(parent_id)
            if parent:
                retained = [child for child in parent["properties"].get("subnets", [])
                            if child["id"].lower() != identifier]
                parent["properties"]["subnets"] = retained + [copy.deepcopy(body)]
        elif "/virtualnetworks/" in identifier and len(identifier.split("/")) == 9:
            body["properties"].setdefault("subnets", [])
            body["properties"].setdefault("virtualNetworkPeerings", [])
        self.resources[identifier] = body
        return 201, {}, copy.deepcopy(body)

    def collection(self, identifier, api):
        if identifier.endswith("/inboundEndpoints"):
            return [copy.deepcopy(value) for key, value in self.resources.items()
                    if key.startswith(identifier.lower() + "/")]
        if identifier.endswith(("/virtualNetworkPeerings", "/virtualNetworkLinks")):
            return [copy.deepcopy(value) for key, value in self.resources.items()
                    if key.startswith(identifier.lower() + "/")]
        kind = ("/dnsresolvers/" if identifier.endswith("/dnsResolvers") else
                "/bastionhosts/" if identifier.endswith("/bastionHosts") else "/virtualnetworkgateways/")
        return [copy.deepcopy(value) for key, value in self.resources.items()
                if key.startswith("/subscriptions/" + identifier.split("/")[2])
                and kind in key and "/inboundendpoints/" not in key]

    def graph(self, method, path, body=None, allowed=(200,)):
        if method == "GET":
            if path.startswith("users/"):
                return {"id": MEMBER}
            if path.startswith("groups?"):
                return {"value": list(copy.deepcopy(self.groups).values())}
            group_id = path.split("/")[1].split("?")[0]
            if "/members?" in path:
                return {"value": [{"id": member} for member in self.members[group_id]]}
            return copy.deepcopy(self.groups[group_id])
        assert not self.read_only
        self.writes.append(("graph", method, path, copy.deepcopy(body)))
        if path == "groups":
            self.groups[GROUP] = {"id": GROUP, **copy.deepcopy(body)}
            self.members[GROUP] = [MEMBER]
            return copy.deepcopy(self.groups[GROUP])
        group_id = path.split("/")[1]
        self.members[group_id].append(body["@odata.id"].rsplit("/", 1)[1])
        return None

    def blob(self, method, blob, data=None, headers=None, allowed=(200,), query=""):
        if method == "GET":
            return (200, {}, copy.deepcopy(self.blobs[blob])) if blob in self.blobs else (404, {}, None)
        assert not self.read_only
        headers = headers or {}
        action = headers.get("x-ms-lease-action")
        if action == "acquire":
            if blob in self.leases:
                raise core.PrerequisiteError("lease-already-present")
            self.leases[blob] = headers["x-ms-proposed-lease-id"]
            if self.on_acquire:
                callback, self.on_acquire = self.on_acquire, None
                callback()
        elif action == "renew":
            assert self.leases.get(blob) == headers["x-ms-lease-id"]
        elif action == "release":
            assert self.leases.pop(blob) == headers["x-ms-lease-id"]
        else:
            if headers.get("If-None-Match") == "*" and blob in self.blobs:
                if 412 in allowed:
                    return 412, {}, None
                raise core.PrerequisiteError("remote-request-failed-412")
            self.blobs[blob] = copy.deepcopy(data)
        return 201 if action in (None, "acquire") else 200, {}, None


@pytest.fixture
def workspace():
    folder = ROOT / (".prerequisites-offline-" + str(uuid4()))
    consumer, source, state = folder / "consumer", folder / "source", folder / "state"
    (consumer / "azurefactory").mkdir(parents=True)
    state.mkdir()
    for relative in core.SOURCE_FILES:
        destination = source / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, destination)
    document = {"schema_version": 2, "generation": "test", "configurations": {}, "bindings": {},
                "factories": [{"id": FACTORY, "kind": "ai", "aifactory_version": "main", "prefix": "aif-", "region": "swedencentral",
                               "scale_sets": [{"id": SCALE, "environment": "dev", "suffix": "001",
                                               "tenant_id": TENANT, "subscription_id": SUB, "orchestrator": "gha"}]}]}
    (consumer / "azurefactory" / "register.json").write_bytes(core.canonical(document))
    try:
        yield consumer, source, state
    finally:
        shutil.rmtree(folder)


def arguments(workspace, **config):
    consumer, source, _ = workspace
    return {"source_root": source, "consumer_root": consumer,
            "scope": {"factory_id": FACTORY, "scale_set_id": SCALE}, "expected_revision": "reviewed-revision",
            "bootstrap_config": {"team_group_name": "factory team", "team_member_email": "owner@example.org",
                                 "access_hub_mode": "integrated", "setup_hub_access": False, **config},
            "context": {"source_payload_sha256": core.source_fingerprint(source)["payload_sha256"],
                        "location_short": "sdc", "seeding_keyvault_id": VAULT,
                        "integrated_vnet_id": COMMON_VNET, "integrated_vnet_cidr": "172.16.0.0/20",
                        "owned_resource_group_ids": [OWNED], "coordination": {
                            "account_id": ACCOUNT, "account_url": "https://canonicalcommonlake.blob.core.windows.net",
                            "container": "factorymeta"}}}


def external_arguments(workspace, setup=True):
    return arguments(workspace, access_hub_mode="external", setup_hub_access=setup,
                     access_hub_subscription_id=EXTERNAL, access_hub_resource_group="shared-hub",
                     access_hub_vnet_name="hub-reviewed", access_hub_vnet_cidr="10.40.0.0/24",
                     vpn_client_cidr="172.30.0.0/24", dev_vnet_cidr="172.16.0.0/20")


def execute(plan, workspace, runtime):
    return core.execute(plan, expected_plan_hash=plan["plan_hash"], state_dir=workspace[2], runtime=runtime,
                        acknowledge_exclusive_writer_governance=True, sleep=lambda _: pytest.fail("unexpected wait"))


def test_execute_prewrite_enrollment_error_persists_rejected_receipt(workspace, monkeypatch):
    runtime = Runtime()
    plan = core.prepare(**arguments(workspace), runtime=runtime)

    def fail_preflight(**kwargs):
        raise core.enrollment.EnrollmentError("fixture-prewrite-enrollment-error")

    monkeypatch.setattr(core, "prepare", fail_preflight)
    with pytest.raises(core.enrollment.EnrollmentError, match="fixture-prewrite-enrollment-error"):
        execute(plan, workspace, runtime)
    receipt = core.read_result(state_dir=workspace[2], plan_id=plan["plan_id"])
    assert receipt["status"] == "rejected"
    assert receipt["error"] == "fixture-prewrite-enrollment-error"
    assert receipt["requires_fresh_review"] is True
    assert receipt["cloud_writes_started"] is False
    assert not runtime.writes and not runtime.blobs


def test_execute_postwrite_enrollment_error_remains_uncertain(workspace):
    runtime = Runtime()
    plan = core.prepare(**arguments(workspace), runtime=runtime)

    def fail_blob(method, blob, data=None, headers=None, allowed=(200,), query=""):
        if method != "GET":
            raise core.enrollment.EnrollmentError("fixture-postwrite-enrollment-error")
        return 404, {}, None

    runtime.blob = fail_blob
    result = execute(plan, workspace, runtime)
    assert result["status"] == "uncertain"
    assert result["error"] == "fixture-postwrite-enrollment-error"
    assert result["cloud_writes_started"] is True
    assert core.read_result(state_dir=workspace[2], plan_id=plan["plan_id"]) == result


def dns_arguments(workspace):
    args = arguments(workspace, dev_vnet_cidr="172.16.0.0/20")
    project_id = "55555555-5555-5555-5555-555555555555"
    path = workspace[0] / "azurefactory" / "register.json"
    document = json.loads(path.read_text())
    document["factories"][0]["projects"] = [{"id": project_id, "number": "001",
        "placements": [{"environment": "dev", "scale_set_id": SCALE}]}]
    path.write_bytes(core.canonical(document))
    common = f"/subscriptions/{SUB}/resourcegroups/aif-esml-common-sdc-dev-001"
    project = f"/subscriptions/{SUB}/resourcegroups/aif-esml-project001-sdc-dev-001-rg"
    identity = common + "/providers/microsoft.managedidentity/userassignedidentities/writer"
    args["scope"]["project_id"] = project_id
    args["context"].update(bootstrap_phase="minimum-foundation", coordination_mode="provider", coordination={},
        provider_serialization={"repository": "https://github.com/example/repo"},
        owned_resource_group_ids=[common, project], project_resource_group_id=project,
        integrated_vnet_id=common + "/providers/microsoft.network/virtualnetworks/common",
        seeding_keyvault_id=common + "/providers/microsoft.keyvault/vaults/seed",
        deployment_identity_id=identity, reuse_deployment_identity=True)
    assignment = f"/subscriptions/{SUB}/providers/Microsoft.Authorization/policyAssignments/central-dns"
    definition = f"/subscriptions/{SUB}/providers/Microsoft.Authorization/policyDefinitions/dns"
    args["bootstrap_config"]["dns_policy_exemption_assignment_ids"] = json.dumps([assignment])
    runtime = Runtime()
    runtime.verify_provider_serialization = lambda proof: None
    runtime.resources = {
        identity: {"id": identity, "properties": {"tenantId": TENANT, "principalId": GROUP, "clientId": MEMBER}},
        assignment.lower(): {"id": assignment, "properties": {"scope": f"/subscriptions/{SUB}",
            "policyDefinitionId": definition}},
        definition.lower(): {"id": definition, "properties": {"policyRule": {
            "if": {"field": "type", "equals": "Microsoft.Network/privateEndpoints"},
            "then": {"effect": "DeployIfNotExists", "details": {
                "type": "Microsoft.Network/privateEndpoints/privateDnsZoneGroups"}}}}},
    }
    return args, runtime, assignment, definition


def test_dns_exact_review_and_minimum_order_before_network(workspace):
    args, runtime, _, _ = dns_arguments(workspace)
    plan = core.prepare(**args, runtime=runtime)
    assert not runtime.writes
    reviews = plan["dns_policy_exemptions"]
    assert len(reviews) == 2 and {x["scope"] for x in reviews} == set(args["context"]["owned_resource_group_ids"])
    assert all(x["category"] == "Waiver" and x["id"].startswith(x["scope"] + "/") for x in reviews)
    result = execute(plan, workspace, runtime)
    assert result["status"] == "succeeded"
    writes = [x[2] for x in runtime.writes if x[0] == "arm"]
    assert writes[:2] == sorted(args["context"]["owned_resource_group_ids"])
    assert set(writes[2:4]) == {x["id"].lower() for x in reviews}
    assert "/virtualnetworks/" in writes[4]
    assert not any(x[0] == "graph" for x in runtime.writes)


@pytest.mark.parametrize("builtin", [False, True])
@pytest.mark.parametrize("effect", ["DeployIfNotExists", "Deny", "Disabled", None])
def test_dns_definition_parameters_and_external_references(workspace, builtin, effect):
    args, runtime, assignment, definition = dns_arguments(workspace)
    policy = runtime.resources[definition.lower()]
    policy["properties"]["parameters"] = {"effect": {"defaultValue": "Deny"},
                                         "privateDnsZoneId": {"type": "String"}}
    policy["properties"]["policyRule"]["then"]["effect"] = "[parameters('effect')]"
    properties = runtime.resources[assignment.lower()]["properties"]
    properties["parameters"] = {"effect": {"value": effect}, "privateDnsZoneId": {
        "value": HUB_RG + "/providers/Microsoft.Network/privateDnsZones/privatelink.vaultcore.azure.net"}}
    if builtin:
        definition = "/providers/Microsoft.Authorization/policyDefinitions/dns"
        policy["id"] = properties["policyDefinitionId"] = definition
        def http(method, url, audience):
            assert method == "GET" and url == core.enrollment.ARM + definition + "?api-version=" + core.POLICY_DEFINITION_API
            return 200, {}, copy.deepcopy(policy)
        runtime.http = http
    before = copy.deepcopy(runtime.resources)
    if effect == "DeployIfNotExists":
        plan = core.prepare(**args, runtime=runtime)
        assert {x["scope"] for x in plan["dns_policy_exemptions"]} == set(args["context"]["owned_resource_group_ids"])
        assert all(x["policy_definition_id"] == definition for x in plan["dns_policy_exemptions"])
    else:
        with pytest.raises(core.PrerequisiteError, match="dns-policy-private-endpoint-dns-dine-only"):
            core.prepare(**args, runtime=runtime)
    assert runtime.resources == before and not runtime.writes


def test_dns_expiry_elapsed_after_review_blocks_before_any_write(workspace, monkeypatch):
    args, runtime, _, _ = dns_arguments(workspace)
    args["bootstrap_config"]["dns_policy_exemption_expires_on"] = "2099-01-01T00:00:00Z"
    expiry = core.datetime.fromisoformat("2099-01-01T00:00:00+00:00").timestamp()
    monkeypatch.setattr(core.time, "time", lambda: expiry - 10)
    plan = core.prepare(**args, runtime=runtime)
    monkeypatch.setattr(core.time, "time", lambda: expiry)
    with pytest.raises(core.PrerequisiteError, match="dns-policy-exemption-expired"):
        execute(plan, workspace, runtime)
    assert not runtime.writes


def test_dns_created_exemptions_get_verified_before_later_resources(workspace):
    args, runtime, _, _ = dns_arguments(workspace)
    plan = core.prepare(**args, runtime=runtime)
    arm, events = runtime.arm, []
    def recorded(method, identifier, *positional, **kwargs):
        events.append((method, identifier.lower()))
        return arm(method, identifier, *positional, **kwargs)
    runtime.arm = recorded
    assert execute(plan, workspace, runtime)["status"] == "succeeded"
    network = next(i for i, (method, identifier) in enumerate(events) if method == "PUT" and "/virtualnetworks/" in identifier)
    for exemption in plan["dns_policy_exemptions"]:
        identifier = exemption["id"].lower()
        put = events.index(("PUT", identifier))
        assert ("GET", identifier) in events[put + 1:network]


def dns_initiative_arguments(workspace):
    args, runtime, assignment, definition = dns_arguments(workspace)
    initiative = definition.replace("policyDefinitions/dns", "policySetDefinitions/Deploy-Private-DNS-Zones")
    assignment_doc = runtime.resources[assignment.lower()]
    assignment_doc["properties"]["policyDefinitionId"] = initiative
    refs, selected = [], []
    for index in range(59):
        identifier = definition + str(index)
        child = copy.deepcopy(runtime.resources[definition.lower()])
        child["id"] = identifier
        child["properties"]["parameters"] = {
            "effect": {"type": "String", "defaultValue": "DeployIfNotExists"},
            "privateDnsZoneId": {"type": "String"}}
        child["properties"]["policyRule"]["then"]["effect"] = "[parameters('effect')]"
        parameters = {"privateDnsZoneId": {"value": "[parameters('zone')]"}}
        if index % 2:
            parameters["effect"] = {"value": "[parameters('dnsEffect')]"}
        if index >= 50:
            child["properties"]["policyRule"]["then"]["effect"] = "Deny" if index < 54 else "Audit"
        else:
            selected.append("dns-" + str(index))
        if index >= 57:
            child["properties"]["policyRule"] = {
                "if": {"field": "type", "equals": "Microsoft.Storage/storageAccounts"},
                "then": {"effect": "DeployIfNotExists", "details": {"type": "Microsoft.Insights/diagnosticSettings"}}}
        runtime.resources[identifier.lower()] = child
        refs.append({"policyDefinitionId": identifier, "policyDefinitionReferenceId": "dns-" + str(index),
                     "parameters": parameters})
    runtime.resources[initiative.lower()] = {"id": initiative, "properties": {
        "displayName": "Deploy-Private-DNS-Zones", "parameters": {
            "dnsEffect": {"type": "String", "defaultValue": "DeployIfNotExists"},
            "zone": {"type": "String", "defaultValue": HUB_RG + "/providers/Microsoft.Network/privateDnsZones/privatelink.vaultcore.azure.net"}},
        "policyDefinitions": refs}}
    return args, runtime, assignment, initiative, refs, sorted(selected)


def test_dns_59_definition_initiative_narrows_refs_and_verifies_before_network(workspace):
    args, runtime, assignment, initiative, refs, selected = dns_initiative_arguments(workspace)
    original_arm = runtime.arm
    def versioned_arm(method, identifier, api, **kwargs):
        if method == "GET" and "/policyassignments/" in identifier.lower():
            assert api == "2022-06-01"
        if method == "GET" and any(kind in identifier.lower() for kind in ("/policydefinitions/", "/policysetdefinitions/")):
            assert api == "2023-04-01"
        return original_arm(method, identifier, api, **kwargs)
    runtime.arm = versioned_arm
    before = copy.deepcopy(runtime.resources)
    plan = core.prepare(**args, runtime=runtime)
    assert len(refs) == 59 and len(selected) == 50 and not runtime.writes
    for review in plan["dns_policy_exemptions"]:
        assert review["body"]["properties"]["policyDefinitionReferenceIds"] == selected
        assert review["policy_definition_reference_ids"] == selected
        assert len(review["policy_evidence_ids"]) == 61
        assert review["assignment_id"] == assignment and review["policy_definition_id"] == initiative
    calls, arm = [], runtime.arm
    def observed(method, identifier, *positional, **kwargs):
        calls.append((method, identifier.lower()))
        return arm(method, identifier, *positional, **kwargs)
    runtime.arm = observed
    assert execute(plan, workspace, runtime)["status"] == "succeeded"
    writes = [identifier for method, identifier in calls if method == "PUT"]
    assert writes[:2] == sorted(args["context"]["owned_resource_group_ids"])
    assert set(writes[2:4]) == {item["id"].lower() for item in plan["dns_policy_exemptions"]}
    network = next(i for i, (method, identifier) in enumerate(calls) if method == "PUT" and "/virtualnetworks/" in identifier)
    for review in plan["dns_policy_exemptions"]:
        put = calls.index(("PUT", review["id"].lower()))
        assert ("GET", review["id"].lower()) in calls[put + 1:network]
    assert all(runtime.resources[key] == value for key, value in before.items())


@pytest.mark.parametrize("selector,version,allowed", [
    ("1.*.*", "1.1.0", True), ("2.*.*", "2.0.1", True),
    ("1.*.*-PREVIEW", "1.0.0-preview", True), ("1.1.*", "1.1.3", True),
    ("1.1.0", "1.1.0", True), ("1.*.*", "2.0.0", False),
    ("1.*.*", "1.0.0-preview", False), ("1.*.*-PREVIEW", "1.0.0", False),
    ("latest", "1.0.0", False), ("1.*.*", None, False),
])
def test_dns_declared_version_must_match_observed_definition(selector, version, allowed):
    definition = {"properties": {"version": version}}
    if allowed:
        core._dns_definition_version(definition, selector)
    else:
        with pytest.raises(core.PrerequisiteError, match="version-selection"):
            core._dns_definition_version(definition, selector)


def test_dns_initiative_pins_actual_wildcard_version_evidence(workspace):
    args, runtime, _, initiative, refs, selected = dns_initiative_arguments(workspace)
    for ref in runtime.resources[initiative.lower()]["properties"]["policyDefinitions"]:
        ref["definitionVersion"] = "1.*.*"
        runtime.resources[ref["policyDefinitionId"].lower()]["properties"]["version"] = "1.1.0"
    plan = core.prepare(**args, runtime=runtime)
    assert plan["can_execute"] and not runtime.writes
    assert all(review["policy_definition_reference_ids"] == selected for review in plan["dns_policy_exemptions"])


@pytest.mark.parametrize("effect", ["Deny", "Audit", "Disabled"])
def test_dns_initiative_assignment_values_override_mapped_effect_but_not_child_defaults(workspace, effect):
    args, runtime, assignment, _, _, _ = dns_initiative_arguments(workspace)
    runtime.resources[assignment.lower()]["properties"]["parameters"] = {"dnsEffect": {"value": effect}}
    plan = core.prepare(**args, runtime=runtime)
    expected = sorted("dns-" + str(index) for index in range(0, 50, 2))
    assert len(expected) == 25
    assert all(review["policy_definition_reference_ids"] == expected for review in plan["dns_policy_exemptions"])
    assert not runtime.writes


@pytest.mark.parametrize("failure", ["put", "blanket-verification"])
def test_dns_initiative_exemption_failure_halts_before_network(workspace, failure):
    args, runtime, _, _, _, _ = dns_initiative_arguments(workspace)
    plan = core.prepare(**args, runtime=runtime)
    if failure == "put":
        runtime.fail_write = lambda identifier: "/policyexemptions/" in identifier
    else:
        arm = runtime.arm
        def corrupt(method, identifier, *args, **kwargs):
            result = arm(method, identifier, *args, **kwargs)
            if method == "PUT" and "/policyexemptions/" in identifier.lower():
                del runtime.resources[identifier.lower()]["properties"]["policyDefinitionReferenceIds"]
            return result
        runtime.arm = corrupt
    assert execute(plan, workspace, runtime)["status"] == "uncertain"
    assert not any("/virtualnetworks/" in entry[2] for entry in runtime.writes)


@pytest.mark.parametrize("change", ["unknown-parent", "unknown-child", "expression", "duplicate-ref",
                                   "wrong-sub", "no-dns", "definition-limit", "read-limit", "byte-limit",
                                   "read-deadline"])
def test_dns_initiative_ambiguous_or_unbounded_discovery_fails_closed(workspace, monkeypatch, change):
    args, runtime, assignment, initiative, refs, _ = dns_initiative_arguments(workspace)
    if change == "unknown-parent":
        refs[0]["parameters"]["privateDnsZoneId"]["value"] = "[parameters('missing')]"
    elif change == "unknown-child":
        child = runtime.resources[refs[0]["policyDefinitionId"].lower()]
        child["properties"]["policyRule"]["then"]["effect"] = "[parameters('unknown')]"
    elif change == "expression":
        refs[0]["parameters"]["effect"] = {"value": "[concat('Deploy', 'IfNotExists')]"}
    elif change == "duplicate-ref":
        refs[1]["policyDefinitionReferenceId"] = refs[0]["policyDefinitionReferenceId"]
    elif change == "wrong-sub":
        refs[0]["policyDefinitionId"] = refs[0]["policyDefinitionId"].replace(SUB, EXTERNAL)
    elif change == "no-dns":
        for ref in refs:
            runtime.resources[ref["policyDefinitionId"].lower()]["properties"]["policyRule"]["then"]["effect"] = "Deny"
    elif change == "definition-limit":
        refs.extend(copy.deepcopy(refs) * 2)
    elif change == "read-limit":
        monkeypatch.setattr(core._DnsPolicyEvidence, "MAX_READS", 2)
    elif change == "byte-limit":
        monkeypatch.setattr(core._DnsPolicyEvidence, "MAX_EVIDENCE_BYTES", 100)
    else:
        now, arm = [0], runtime.arm
        monkeypatch.setattr(core.time, "monotonic", lambda: now[0])
        def slow(*args, **kwargs):
            result = arm(*args, **kwargs)
            now[0] += 121
            return result
        runtime.arm = slow
    with pytest.raises(core.PrerequisiteError):
        core.prepare(**args, runtime=runtime)
    assert not runtime.writes


@pytest.mark.parametrize("scope", ["builtin", "management-group"])
def test_dns_initiative_definition_documents_use_validated_arm_scope(workspace, scope):
    args, runtime, assignment, initiative, refs, selected = dns_initiative_arguments(workspace)
    group = "/providers/Microsoft.Management/managementGroups/landing-zone"
    prefix = "" if scope == "builtin" else group
    document = runtime.resources.pop(initiative.lower())
    document["id"] = prefix + "/providers/Microsoft.Authorization/policySetDefinitions/Deploy-Private-DNS-Zones"
    runtime.resources[assignment.lower()]["properties"]["policyDefinitionId"] = document["id"]
    documents = {document["id"].lower(): document}
    for ref in refs:
        child = runtime.resources.pop(ref["policyDefinitionId"].lower())
        name = child["id"].rsplit("/", 1)[1]
        child["id"] = ref["policyDefinitionId"] = prefix + "/providers/Microsoft.Authorization/policyDefinitions/" + name
        documents[child["id"].lower()] = child
    if scope == "management-group":
        documents[group.lower()] = {"id": group, "properties": {"children": [
            {"id": group + "/child", "children": [{"id": "/subscriptions/" + SUB, "type": "/subscriptions"}]}]}}
    reads = []
    def http(method, url, audience):
        assert method == "GET" and url.startswith(core.enrollment.ARM + "/providers/")
        assert audience == core.enrollment.ARM + "/"
        identifier = url.split("?")[0].removeprefix(core.enrollment.ARM).lower()
        reads.append(identifier)
        return 200, {}, copy.deepcopy(documents[identifier])
    runtime.http = http
    plan = core.prepare(**args, runtime=runtime)
    assert plan["dns_policy_exemptions"][0]["policy_definition_reference_ids"] == selected
    assert len(reads) == len(set(reads)) == 60 + (scope == "management-group")
    assert not runtime.writes


@pytest.mark.parametrize("change", ["selected", "excluded", "mapping", "initiative-default"])
def test_dns_initiative_all_child_evidence_and_parameter_drift_blocks_execution(workspace, change):
    args, runtime, _, initiative, refs, _ = dns_initiative_arguments(workspace)
    plan = core.prepare(**args, runtime=runtime)
    if change in ("selected", "excluded"):
        child = runtime.resources[refs[0 if change == "selected" else 58]["policyDefinitionId"].lower()]
        child["properties"]["description"] = "changed after review"
    elif change == "mapping":
        refs[0]["parameters"]["privateDnsZoneId"]["value"] = HUB_RG + "/providers/Microsoft.Network/privateDnsZones/other"
    else:
        runtime.resources[initiative.lower()]["properties"]["parameters"]["zone"]["defaultValue"] += "-changed"
    with pytest.raises(core.PrerequisiteError):
        execute(plan, workspace, runtime)
    assert not runtime.writes


def test_dns_initiative_expiry_during_discovery_cannot_produce_an_executable_plan(workspace, monkeypatch):
    args, runtime, _, _, _, _ = dns_initiative_arguments(workspace)
    args["bootstrap_config"]["dns_policy_exemption_expires_on"] = "2099-01-01T00:00:00Z"
    expiry = core.datetime.fromisoformat("2099-01-01T00:00:00+00:00").timestamp()
    now, arm = [expiry - 1], runtime.arm
    monkeypatch.setattr(core.time, "time", lambda: now[0])
    def elapsed(method, identifier, *args, **kwargs):
        result = arm(method, identifier, *args, **kwargs)
        if "/policydefinitions/" in identifier.lower():
            now[0] = expiry
        return result
    runtime.arm = elapsed
    with pytest.raises(core.PrerequisiteError, match="dns-policy-exemption-expired"):
        core.prepare(**args, runtime=runtime)
    assert not runtime.writes


@pytest.mark.parametrize("change", [None, "blanket", "extra-deny", "missing", "duplicate", "expiry"])
def test_dns_initiative_existing_exemption_requires_exact_refset_and_expiry(workspace, change):
    args, runtime, _, _, _, selected = dns_initiative_arguments(workspace)
    args["bootstrap_config"]["dns_policy_exemption_expires_on"] = "2099-01-01T00:00:00Z"
    plan = core.prepare(**args, runtime=runtime)
    for review in plan["dns_policy_exemptions"]:
        document = {"id": review["id"], **copy.deepcopy(review["body"])}
        document["properties"]["policyDefinitionReferenceIds"] = list(reversed(selected))
        document["properties"]["expiresOn"] = "2099-01-01T00:00:00.0000000Z"
        if change == "blanket":
            del document["properties"]["policyDefinitionReferenceIds"]
        elif change == "extra-deny":
            document["properties"]["policyDefinitionReferenceIds"].append("dns-50")
        elif change == "missing":
            document["properties"]["policyDefinitionReferenceIds"].pop()
        elif change == "duplicate":
            document["properties"]["policyDefinitionReferenceIds"].append(selected[0])
        elif change == "expiry":
            document["properties"]["expiresOn"] = "2099-01-02T00:00:00Z"
        runtime.resources[review["id"].lower()] = document
    if change:
        with pytest.raises(core.PrerequisiteError, match="dns-policy-existing-exemption-conflict"):
            core.prepare(**args, runtime=runtime)
    else:
        fresh = core.prepare(**args, runtime=runtime)
        assert not any("/policyexemptions/" in effect["id"].lower() for effect in fresh["effects"])
    assert not runtime.writes


@pytest.mark.parametrize("ancestor", [True, False])
def test_dns_initiative_management_group_definition_must_be_verified_ancestor(workspace, ancestor):
    args, runtime, _, _, refs, _ = dns_initiative_arguments(workspace)
    group = "/providers/Microsoft.Management/managementGroups/landing-zone"
    child = runtime.resources[refs[0]["policyDefinitionId"].lower()]
    child["id"] = refs[0]["policyDefinitionId"] = group + "/providers/Microsoft.Authorization/policyDefinitions/dns"
    documents = {group.lower(): {"id": group, "properties": {"children": [
        {"id": "/subscriptions/" + (SUB if ancestor else EXTERNAL), "type": "/subscriptions"}]}},
        child["id"].lower(): child}
    def http(method, url, audience):
        assert method == "GET" and url.startswith(core.enrollment.ARM + "/providers/")
        assert audience == core.enrollment.ARM + "/"
        return 200, {}, copy.deepcopy(documents[url.split("?")[0].removeprefix(core.enrollment.ARM).lower()])
    runtime.http = http
    if ancestor:
        plan = core.prepare(**args, runtime=runtime)
        assert group.lower() in plan["dns_policy_exemptions"][0]["policy_evidence_ids"]
    else:
        with pytest.raises(core.PrerequisiteError, match="management-group-not-ancestor"):
            core.prepare(**args, runtime=runtime)
    assert not runtime.writes


@pytest.mark.parametrize("change", ["wrong-subscription", "missing", "deny", "initiative", "not-scope", "arbitrary-group"])
def test_dns_scope_and_assignment_blockers(workspace, change):
    args, runtime, assignment, definition = dns_arguments(workspace)
    if change == "wrong-subscription":
        args["bootstrap_config"]["dns_policy_exemption_assignment_ids"] = json.dumps([assignment.replace(SUB, EXTERNAL)])
    elif change == "missing":
        del runtime.resources[assignment.lower()]
    elif change == "deny":
        runtime.resources[definition.lower()]["properties"]["policyRule"]["then"]["effect"] = "Deny"
    elif change == "initiative":
        runtime.resources[assignment.lower()]["properties"]["policyDefinitionId"] = definition.replace("policyDefinitions", "policySetDefinitions")
    elif change == "not-scope":
        runtime.resources[assignment.lower()]["properties"]["notScopes"] = [args["context"]["owned_resource_group_ids"][0]]
    else:
        args["context"]["owned_resource_group_ids"].append(OWNED)
    with pytest.raises(core.PrerequisiteError):
        core.prepare(**args, runtime=runtime)
    assert not runtime.writes


@pytest.mark.parametrize("change", ["expiry", "policy-drift", "caller-drift", "existing-conflict", "put-failure", "verify-failure"])
def test_dns_failures_never_advance(workspace, change, monkeypatch):
    args, runtime, assignment, definition = dns_arguments(workspace)
    plan = core.prepare(**args, runtime=runtime)
    exemption = plan["dns_policy_exemptions"][0]
    if change == "expiry":
        args["bootstrap_config"]["dns_policy_exemption_expires_on"] = "2000-01-01T00:00:00Z"
        with pytest.raises(core.PrerequisiteError):
            core.prepare(**args, runtime=runtime)
        return
    if change == "policy-drift":
        runtime.resources[definition.lower()]["properties"]["policyRule"]["then"]["effect"] = "Deny"
    elif change == "caller-drift":
        plan["bootstrap_config"]["dns_policy_exemption_expires_on"] = "2099-01-01T00:00:00Z"
    elif change == "existing-conflict":
        runtime.resources[exemption["id"].lower()] = {"properties": {"policyAssignmentId": "unrelated"}}
    elif change == "put-failure":
        runtime.fail_write = lambda identifier: "/policyexemptions/" in identifier
    else:
        arm = runtime.arm
        def corrupt(method, identifier, *a, **kw):
            result = arm(method, identifier, *a, **kw)
            if method == "PUT" and "/policyexemptions/" in identifier.lower():
                runtime.resources[identifier.lower()]["properties"]["exemptionCategory"] = "Mitigated"
            return result
        runtime.arm = corrupt
    if change in ("put-failure", "verify-failure"):
        result = execute(plan, workspace, runtime)
        assert result["status"] == "uncertain"
        assert not any("/virtualnetworks/" in x[2] for x in runtime.writes)
    else:
        with pytest.raises(core.PrerequisiteError):
            execute(plan, workspace, runtime)
        assert not runtime.writes


def test_prepare_readonly_and_no_hub_is_independent(workspace):
    runtime = Runtime()
    consumer = workspace[0]
    before = (consumer / "azurefactory" / "register.json").read_bytes()
    plan = core.prepare(**arguments(workspace), runtime=runtime)
    assert plan["can_execute"] and plan["bindings"]["network"]["mode"] == "none"
    assert not runtime.writes and not runtime.blobs
    assert [x["id"] for x in plan["effects"]] == [VAULT]
    assert (consumer / "azurefactory" / "register.json").read_bytes() == before
    assert not list(workspace[2].iterdir())


@pytest.mark.parametrize("external", [False, True])
def test_explicit_single_writer_retains_topology_without_blob(workspace, external):
    runtime = Runtime()
    args = external_arguments(workspace, setup=False) if external else arguments(workspace)
    args["bootstrap_config"]["coordination_mode"] = "single-writer"
    proof = {"repository": "https://github.com/reviewed/private", "ref": "refs/heads/aifactory-bootstrap-lock",
             "sha": "a" * 40}
    args["context"].update(coordination={}, coordination_mode="provider", provider_serialization=proof)
    checked = []
    runtime.verify_provider_serialization = lambda actual: checked.append(actual) if actual == proof else pytest.fail("reservation changed")
    runtime.blob = lambda *a, **k: pytest.fail("single-writer must never contact Blob")
    plan = core.prepare(**args, runtime=runtime)
    assert plan["can_execute"], plan["blockers"]
    assert plan["bootstrap_config"] == args["bootstrap_config"]
    assert not any("microsoft.storage" in effect.get("id", "") for effect in plan["effects"])
    assert "hub_private_endpoint_subnet_id" not in plan["bindings"]
    result = execute(plan, workspace, runtime)
    assert result["status"] == "succeeded", result.get("error", result)
    assert result["bindings"]["network"]["mode"] == ("external" if external else "none")
    assert checked and not runtime.leases
    assert not result["coordination"]


def test_provider_hub_bypass_requires_explicit_mode_and_reservation(workspace):
    args = external_arguments(workspace, setup=False)
    args["context"].update(coordination={}, coordination_mode="provider", provider_serialization={})
    runtime = Runtime()
    runtime.verify_provider_serialization = lambda proof: pytest.fail("implicit bypass reached reservation")
    with pytest.raises(core.PrerequisiteError, match="hub-requires-shared"):
        core.prepare(**args, runtime=runtime)
    args["bootstrap_config"]["coordination_mode"] = "single-writer"
    def denied(proof):
        raise core.PrerequisiteError("reservation-unverified")
    runtime.verify_provider_serialization = denied
    with pytest.raises(core.PrerequisiteError, match="reservation-unverified"):
        core.prepare(**args, runtime=runtime)


def test_single_writer_rejects_blob_coordinates(workspace):
    args = arguments(workspace, coordination_mode="single-writer")
    with pytest.raises(core.PrerequisiteError, match="single-writer-requires-provider"):
        core.prepare(**args, runtime=Runtime())


def test_backend_plan_schema_and_explicit_capabilities(workspace):
    runtime = Runtime()
    args = arguments(workspace)
    args["scope"]["environment"] = "dev"
    plan = core.prepare(**args, runtime=runtime)
    assert {"contract_version", "can_execute", "blockers", "effects", "commands", "auth_scopes",
            "source_hashes", "input_hash", "plan_hash", "stages", "preconditions"} <= set(plan)
    assert len(plan["commands"]) == len(plan["effects"])
    assert plan["commands"][0]["method"] == "PUT"
    assert core.capabilities()["implemented_stages"] == ["privileged-prerequisites"]
    assert core.capabilities()["cold_start_supported"] is False
    assert core.capabilities()["supports_restricted_wizard"] is False
    args["scope"]["environment"] = "prod"
    with pytest.raises(core.PrerequisiteError, match="initial-dev-environment-required"):
        core.prepare(**args, runtime=runtime)


def load_snapshot_in_isolated_python(source, expected_hash, cwd):
    code = (
        "import json,sys;from pathlib import Path;"
        "sys.path.insert(0,str(Path(sys.argv[1])/'bootstrap'/'lib'));"
        "import registered_prerequisites as p;"
        "source=p.verify_source_snapshot(source_root=sys.argv[1],expected_payload_sha256=sys.argv[2]);"
        "print(json.dumps({'source':source,'capabilities':p.capabilities()}))"
    )
    return REAL_SUBPROCESS_RUN([sys.executable, "-I", "-B", "-c", code, str(source), expected_hash],
                               cwd=cwd, capture_output=True, text=True, timeout=30)


def test_real_isolated_source_bundle_resolves_exact_pinned_unpublished_bytes(workspace):
    consumer, source, _ = workspace
    # A consumer-supplied module must not shadow the pinned helper dependencies.
    (consumer / "factory_enrollment.py").write_text("raise RuntimeError('consumer-module-must-not-load')\n")
    expected = core.source_fingerprint(source)
    result = load_snapshot_in_isolated_python(source, expected["payload_sha256"], consumer)
    assert result.returncode == 0, result.stderr
    resolved = json.loads(result.stdout)
    assert resolved["source"] == expected
    assert resolved["source"]["kind"] == "reviewed-local-payload"
    assert resolved["source"]["published_ref_verified"] is False
    assert resolved["source"]["verification"] == "exact-local-file-bytes-only"
    assert "commit" not in resolved["source"]
    assert resolved["capabilities"]["cold_start_supported"] is False


def test_real_old_bundle_missing_helper_does_not_fall_back_to_worktree_or_main(workspace):
    consumer, source, _ = workspace
    expected_hash = core.source_fingerprint(source)["payload_sha256"]
    (source / core.SOURCE_FILES[0]).unlink()
    result = load_snapshot_in_isolated_python(source, expected_hash, consumer)
    assert result.returncode != 0
    assert "ModuleNotFoundError" in result.stderr
    assert not result.stdout.strip()
    with pytest.raises(core.PrerequisiteError, match="privileged-source-file-missing"):
        core.verify_source_snapshot(source_root=source, expected_payload_sha256=expected_hash)


def test_real_bundle_modified_after_pin_requires_a_new_review(workspace):
    consumer, source, _ = workspace
    expected_hash = core.source_fingerprint(source)["payload_sha256"]
    path = source / core.SOURCE_FILES[-1]
    path.write_bytes(path.read_bytes() + b"\n# Unreviewed local change.\n")
    result = load_snapshot_in_isolated_python(source, expected_hash, consumer)
    assert result.returncode != 0
    assert "reviewed-source-payload-required" in result.stderr
    assert not result.stdout.strip()


def test_different_loaded_dependency_cannot_impersonate_reviewed_bundle(workspace):
    source = workspace[1]
    path = source / core.SOURCE_FILES[-1]
    path.write_bytes(path.read_bytes() + b"\n# Different from this process's already-loaded module.\n")
    new_hash = core.source_fingerprint(source)["payload_sha256"]
    with pytest.raises(core.PrerequisiteError, match="loaded-prerequisite-code-differs"):
        core.verify_source_snapshot(source_root=source, expected_payload_sha256=new_hash)


def test_backend_default_cidrs_are_preserved_and_large_hub_is_bounded(workspace):
    runtime = Runtime()
    runtime.resources[COMMON_VNET]["properties"]["addressSpace"]["addressPrefixes"] = ["172.16.0.0/18"]
    args = external_arguments(workspace)
    del args["bootstrap_config"]["vpn_client_cidr"]
    del args["bootstrap_config"]["dev_vnet_cidr"]
    args["bootstrap_config"]["access_hub_vnet_cidr"] = "10.0.0.0/8"
    plan = core.prepare(**args, runtime=runtime)
    assert plan["can_execute"], plan["blockers"]
    gateway = next(e for e in plan["effects"] if "/virtualNetworkGateways/" in e.get("id", ""))
    properties = gateway["body"]["properties"]
    assert properties["customRoutes"]["addressPrefixes"] == ["172.16.0.0/18"]
    assert properties["vpnClientConfiguration"]["vpnClientAddressPool"]["addressPrefixes"] == ["172.31.240.0/24"]
    subnet = next(e for e in plan["effects"] if e.get("id", "").endswith("/subnets/GatewaySubnet"))
    assert subnet["body"]["properties"]["addressPrefix"] == "10.255.255.224/27"


@pytest.mark.parametrize("version,allowed", [("main", True), ("125", True), ("1.25", True), ("124", False)])
def test_only_modern_registered_versions_are_supported(workspace, version, allowed):
    runtime = Runtime()
    path = workspace[0] / "azurefactory" / "register.json"
    document = json.loads(path.read_text())
    document["factories"][0]["aifactory_version"] = version
    path.write_bytes(core.canonical(document))
    if allowed:
        assert core.prepare(**arguments(workspace), runtime=runtime)["can_execute"]
    else:
        with pytest.raises(core.PrerequisiteError, match="require-main-or-v125-plus"):
            core.prepare(**arguments(workspace), runtime=runtime)
    assert not runtime.writes


def test_group_and_vault_execute_with_durable_proof_and_one_use(workspace):
    runtime = Runtime(group_exists=False)
    args = arguments(workspace)
    plan = core.prepare(**args, runtime=runtime)
    result = execute(plan, workspace, runtime)
    assert result["status"] == "succeeded", result
    assert result["bindings"]["team_group_id"] == GROUP
    assert result["requires_downstream_review"] and result["enrollment_required"]
    assert not result["runtime_ready"] and not result["runtime_binding_published"]
    assert runtime.resources[VAULT]["properties"]["enabledForTemplateDeployment"] is True
    assert not runtime.leases
    durable = json.loads((workspace[2] / (plan["plan_id"] + ".json")).read_text())
    assert durable == result
    assert core.read_result(state_dir=workspace[2], plan_id=plan["plan_id"]) == result
    assert durable["source"] == plan["source"]
    assert durable["scope"] == plan["scope"]
    assert {"status", "stage_results", "outputs", "changed", "reconciliation_required", "receipt_path"} <= set(result)
    assert result["outputs"] == result["bindings"]
    assert result["changed"] is True and result["stage_results"][0]["status"] == "succeeded"
    writes = copy.deepcopy(runtime.writes)
    with pytest.raises((core.PrerequisiteError, FileExistsError)):
        execute(plan, workspace, runtime)
    assert runtime.writes == writes


class LaggingGraph(Runtime):
    """Graph right after a write, as observed on 2026-10-22: the new group answers 404 by ID, and the group and its
    new member are missing from filter and member-list reads for a while. Writes themselves are never affected."""

    def __init__(self, *, group_exists=False, id_misses=0, member_misses=0, filter_misses=0, user_misses=0):
        super().__init__(group_exists=group_exists)
        self.id_misses, self.member_misses, self.filter_misses = id_misses, member_misses, filter_misses
        self.user_misses = user_misses
        self.written = False

    def graph(self, method, path, body=None, allowed=(200,)):
        if method == "GET" and self.written:
            if path.startswith("users/") and self.user_misses:
                self.user_misses -= 1
                raise core.PrerequisiteError("graph-request-failed-404")
            if path.startswith("groups?") and self.filter_misses:
                self.filter_misses -= 1
                return {"value": []}
            if path.startswith("groups/" + GROUP + "/members?") and self.member_misses:
                self.member_misses -= 1
                return {"value": []}
            if path.startswith("groups/" + GROUP + "?") and self.id_misses:
                self.id_misses -= 1
                if 404 not in allowed:
                    raise core.PrerequisiteError("graph-request-failed-404")
                return {"error": {"code": "Request_ResourceNotFound", "message": "Not replicated yet."}}
        value = super().graph(method, path, body, allowed)
        self.written = self.written or method == "POST"
        return value


def execute_with_waits(plan, workspace, runtime, waits):
    return core.execute(plan, expected_plan_hash=plan["plan_hash"], state_dir=workspace[2], runtime=runtime,
                        acknowledge_exclusive_writer_governance=True, sleep=waits.append)


def graph_posts(runtime, path):
    return [write for write in runtime.writes if write[:3] == ("graph", "POST", path)]


def test_a_new_group_is_read_back_until_graph_shows_it_with_its_member_and_name(workspace):
    runtime = LaggingGraph(id_misses=2, member_misses=1, filter_misses=2)
    plan = core.prepare(**arguments(workspace), runtime=runtime)
    waits = []
    result = execute_with_waits(plan, workspace, runtime, waits)
    assert result["status"] == "succeeded", result
    assert result["bindings"]["team_group_id"] == GROUP
    assert len(graph_posts(runtime, "groups")) == 1, "only reads are repeated, never the create"
    assert len(waits) == 5 and sum(waits) < 60


def test_an_added_member_is_read_back_until_graph_lists_it(workspace):
    runtime = LaggingGraph(group_exists=True, member_misses=2)
    runtime.members[GROUP] = []
    plan = core.prepare(**arguments(workspace), runtime=runtime)
    waits = []
    result = execute_with_waits(plan, workspace, runtime, waits)
    assert result["status"] == "succeeded", result
    assert len(graph_posts(runtime, "groups/" + GROUP + "/members/$ref")) == 1
    assert len(waits) == 2


@pytest.mark.parametrize("lag, code", [
    ({"id_misses": 1000}, "created-entra-group-not-verified"),
    ({"member_misses": 1000}, "created-entra-group-membership-not-verified"),
    ({"filter_misses": 1000}, "post-prerequisite-state-not-verified"),
])
def test_a_group_graph_never_shows_stays_uncertain_after_a_bounded_wait(workspace, lag, code):
    runtime = LaggingGraph(**lag)
    plan = core.prepare(**arguments(workspace), runtime=runtime)
    waits = []
    result = execute_with_waits(plan, workspace, runtime, waits)
    assert result["status"] == "uncertain" and result["error"] == code, result
    assert result["bindings"]["team_group_id"] == GROUP
    assert len(graph_posts(runtime, "groups")) == 1
    assert 0 < sum(waits) <= 360


@pytest.mark.parametrize("include_member_fields", [False, True])
def test_explicit_group_reuse_preserves_members_without_user_lookup(workspace, monkeypatch, include_member_fields):
    runtime = Runtime()
    runtime.members[GROUP] = []
    args = arguments(workspace, team_group_id=GROUP)
    if not include_member_fields:
        args["bootstrap_config"].pop("team_group_name")
        args["bootstrap_config"].pop("team_member_email")
    groups, members = copy.deepcopy(runtime.groups), copy.deepcopy(runtime.members)
    graph = runtime.graph
    reads = []

    def group_read_only(method, path, *args, **kwargs):
        assert method == "GET" and path == (
            "groups/" + GROUP + "?$select=id,displayName,securityEnabled,mailEnabled,isAssignableToRole,groupTypes")
        reads.append(path)
        return graph(method, path, *args, **kwargs)

    monkeypatch.setattr(runtime, "graph", group_read_only)
    plan = core.prepare(**args, runtime=runtime)
    assert plan["can_execute"] and plan["bindings"]["team_group_id"] == GROUP
    assert not any(effect["kind"].startswith("group-") for effect in plan["effects"])
    assert "/tenants/" + TENANT + "/groups/" + GROUP in plan["lock_scopes"]
    assert next(scope["permissions"] for scope in plan["auth_scopes"]
                if scope["service"] == "graph") == ["Group.Read.All"]
    result = execute(plan, workspace, runtime)
    assert result["status"] == "succeeded", result
    assert result["bindings"]["team_group_id"] == GROUP
    assert reads and runtime.groups == groups and runtime.members == members
    assert not any(write[0] == "graph" for write in runtime.writes)


@pytest.mark.parametrize("identifier", ["not-a-guid", "00000000-0000-0000-0000-000000000000", 1, True])
def test_explicit_group_rejects_invalid_id_before_graph(workspace, monkeypatch, identifier):
    runtime = Runtime()
    monkeypatch.setattr(runtime, "graph", lambda *args, **kwargs: pytest.fail("invalid ID reached Graph"))
    with pytest.raises(core.PrerequisiteError, match="invalid-guid"):
        core.prepare(**arguments(workspace, team_group_id=identifier), runtime=runtime)
    assert not runtime.writes


@pytest.mark.parametrize("response", [None, {}, [], {"id": MEMBER}, {"id": "not-a-guid"}])
def test_explicit_group_requires_exact_group_response(workspace, monkeypatch, response):
    runtime = Runtime()
    monkeypatch.setattr(runtime, "graph", lambda *args, **kwargs: copy.deepcopy(response))
    with pytest.raises(core.PrerequisiteError, match="explicit-entra-team-group-id-mismatch"):
        core.prepare(**arguments(workspace, team_group_id=GROUP), runtime=runtime)
    assert not runtime.writes


def test_explicit_group_missing_never_falls_back_to_name_creation(workspace, monkeypatch):
    runtime = Runtime(group_exists=False)
    reads = []

    def missing(method, path, *args, **kwargs):
        reads.append((method, path))
        assert method == "GET" and path.startswith("groups/" + GROUP + "?")
        raise core.PrerequisiteError("graph-request-failed-404")

    monkeypatch.setattr(runtime, "graph", missing)
    with pytest.raises(core.PrerequisiteError, match="^explicit-entra-team-group-not-found") as raised:
        core.prepare(**arguments(workspace, team_group_id=GROUP), runtime=runtime)
    assert raised.value.code == "explicit-entra-team-group-not-found"
    assert GROUP in str(raised.value) and "object ID" in str(raised.value)
    assert len(reads) == 1 and not runtime.writes


# 2026-12-17: a guest's team_member_email was auto-filled with their home address (az account show user.name), and
# the preflight stopped on a bare graph-request-failed-404. In the factory tenant a guest's UPN is the #EXT# one.
def test_a_team_member_graph_cannot_find_is_named_with_the_guest_upn_hint(workspace, monkeypatch):
    runtime = Runtime()
    reads = []

    def unknown_user(method, path, *args, **kwargs):
        reads.append((method, path))
        assert method == "GET" and path.startswith("users/")
        raise core.PrerequisiteError("graph-request-failed-404")

    monkeypatch.setattr(runtime, "graph", unknown_user)
    with pytest.raises(core.PrerequisiteError, match="^entra-team-member-not-found") as raised:
        core.prepare(**arguments(workspace, team_member_email="alex@home.example"), runtime=runtime)
    assert raised.value.code == "entra-team-member-not-found"
    message = str(raised.value)
    assert "alex@home.example" in message and "#EXT#" in message and "user.name" in message
    assert len(reads) == 1 and not runtime.writes


@pytest.mark.parametrize("explicit", [False, True])
@pytest.mark.parametrize("status", [401, 403, 500])
def test_other_team_lookup_failures_keep_their_graph_status_code(workspace, monkeypatch, explicit, status):
    runtime = Runtime()
    monkeypatch.setattr(runtime, "graph", lambda *args, **kwargs: (_ for _ in ()).throw(
        core.PrerequisiteError("graph-request-failed-" + str(status))))
    config = {"team_group_id": GROUP} if explicit else {}
    with pytest.raises(core.PrerequisiteError, match="^graph-request-failed-" + str(status) + "$") as raised:
        core.prepare(**arguments(workspace, **config), runtime=runtime)
    assert raised.value.code == "graph-request-failed-" + str(status)


def test_a_team_member_lookup_graph_misses_after_writes_is_still_read_again(workspace):
    # The post-write read-back retried graph-request-failed-404; the named code keeps that bounded retry.
    runtime = LaggingGraph(group_exists=True, user_misses=1)
    runtime.members[GROUP] = []
    plan = core.prepare(**arguments(workspace), runtime=runtime)
    waits = []
    result = execute_with_waits(plan, workspace, runtime, waits)
    assert result["status"] == "succeeded", result
    assert waits


def test_explicit_group_reuse_rejects_wrong_token_tenant(graph_transport):
    graph_transport.claims = {"tid": EXTERNAL}
    builder = core.Builder(graph_transport.cloud)
    with pytest.raises(core.PrerequisiteError, match="graph-token-tenant-or-lifetime-mismatch"):
        core._group(builder, {"team_group_id": GROUP}, {"tenant_id": TENANT})
    assert not graph_transport.calls and not builder.effects


def test_explicit_group_reuse_rejects_configured_tenant_mismatch(workspace):
    runtime = Runtime()
    with pytest.raises(core.PrerequisiteError, match="registered-config-mismatch:tenant_id"):
        core.prepare(**arguments(workspace, team_group_id=GROUP, tenant_id=EXTERNAL), runtime=runtime)
    assert not runtime.writes


def test_name_selected_group_still_adds_reviewed_missing_member(workspace):
    runtime = Runtime()
    runtime.members[GROUP] = []
    plan = core.prepare(**arguments(workspace), runtime=runtime)
    assert {"kind": "group-member-add", "group_id": GROUP, "member_id": MEMBER} in plan["effects"]
    assert next(scope["permissions"] for scope in plan["auth_scopes"]
                if scope["service"] == "graph") == ["Group.ReadWrite.All", "User.Read.All"]
    result = execute(plan, workspace, runtime)
    assert result["status"] == "succeeded", result
    assert runtime.members[GROUP] == [MEMBER]


@pytest.mark.parametrize("field,code", [
    ("team_group_name", "team-group-name-required"), ("team_member_email", "team-member-email-required")])
def test_name_selected_group_still_requires_name_and_member(workspace, field, code):
    runtime = Runtime()
    args = arguments(workspace)
    args["bootstrap_config"].pop(field)
    with pytest.raises(core.PrerequisiteError, match=code):
        core.prepare(**args, runtime=runtime)
    assert not runtime.writes


def test_external_network_plan_never_enrolls_or_tags_hub_as_owned(workspace):
    runtime = Runtime()
    plan = core.prepare(**external_arguments(workspace), runtime=runtime)
    assert plan["can_execute"], plan["blockers"]
    external = [e for e in plan["effects"] if e.get("id", "").lower().startswith(HUB_RG)]
    assert external and all(e["ownership"] == "external-retain-never-enroll-or-delete" for e in external)
    assert all("aifactory.factory_id" not in e.get("body", {}).get("tags", {}) for e in external)
    assert HUB_RG in plan["lock_scopes"]
    assert HUB_RG not in plan["context"]["owned_resource_group_ids"]
    assert plan["bindings"]["network"]["owned"] is False
    assert len([e for e in external if "/virtualNetworkGateways/" in e.get("id", "")]) == 1
    assert not runtime.writes


def test_new_external_network_executes_and_verifies_real_arm_shapes(workspace):
    runtime = Runtime()
    plan = core.prepare(**external_arguments(workspace), runtime=runtime)
    result = execute(plan, workspace, runtime)
    assert result["status"] == "succeeded", result
    network = result["bindings"]["network"]
    gateway = runtime.resources[network["gateway_id"].lower()]["properties"]
    assert gateway["vpnClientConfiguration"]["vpnAuthenticationTypes"] == ["AAD"]
    assert gateway["customRoutes"]["addressPrefixes"] == ["172.16.0.0/20"]
    assert runtime.resources[HUB]["properties"]["dhcpOptions"]["dnsServers"] == [network["resolver_inbound_ip"]]
    assert not runtime.leases


def existing_gateway(runtime, compatible=True):
    runtime.resources[HUB_RG] = {"id": HUB_RG, "location": "swedencentral"}
    runtime.resources[HUB] = {"id": HUB, "location": "swedencentral", "properties": {
        "addressSpace": {"addressPrefixes": ["10.40.0.0/24"]}, "dhcpOptions": {"dnsServers": ["10.40.0.10"]}}}
    identifier = HUB_RG + "/providers/microsoft.network/virtualnetworkgateways/corporate-gateway-not-generated"
    runtime.resources[identifier] = {"id": identifier, "properties": {
        "gatewayType": "Vpn", "vpnType": "RouteBased", "provisioningState": "Succeeded", "ipConfigurations": [{
            "properties": {"subnet": {"id": HUB + "/subnets/GatewaySubnet"}}}],
        "customRoutes": {"addressPrefixes": ["172.16.0.0/20", "10.42.0.0/24"]},
        "vpnClientConfiguration": {"vpnClientAddressPool": {"addressPrefixes": ["172.30.0.0/24"]},
            "vpnClientProtocols": ["OpenVPN"], "vpnAuthenticationTypes": ["AAD"],
            "aadTenant": "https://login.microsoftonline.com/" + TENANT,
            "aadAudience": "c632b3df-fb67-4d84-bdcf-b95ad541b5c8",
            "aadIssuer": "https://sts.windows.net/" + TENANT + "/"}}}
    if not compatible:
        runtime.resources[identifier]["properties"]["vpnClientConfiguration"]["vpnClientProtocols"] = ["IkeV2"]
    resolver = HUB_RG + "/providers/microsoft.network/dnsresolvers/corporate-dns"
    runtime.resources[resolver] = {"id": resolver, "properties": {"virtualNetwork": {"id": HUB},
                                                              "provisioningState": "Succeeded"}}
    endpoint = resolver + "/inboundendpoints/corporate"
    runtime.resources[endpoint] = {"id": endpoint, "properties": {
        "provisioningState": "Succeeded", "ipConfigurations": [{"privateIpAddress": "10.40.0.10"}]}}
    return identifier


def test_arbitrary_existing_gateway_binds_exact_id_without_overwrite(workspace):
    runtime = Runtime()
    identifier = existing_gateway(runtime)
    plan = core.prepare(**external_arguments(workspace), runtime=runtime)
    assert plan["can_execute"], plan["blockers"]
    assert plan["bindings"]["network"]["gateway_id"] == identifier
    assert plan["bindings"]["network"]["gateway_reused_unchanged"] is True
    assert not any("virtualnetworkgateways" in e.get("id", "").lower() or e["kind"] == "vnet-dns"
                   for e in plan["effects"])
    before = copy.deepcopy(runtime.resources[identifier])
    result = execute(plan, workspace, runtime)
    assert result["status"] == "succeeded", result
    assert runtime.resources[identifier] == before


def test_incompatible_gateway_blocks_before_any_write_with_exact_id(workspace):
    runtime = Runtime()
    identifier = existing_gateway(runtime, compatible=False)
    plan = core.prepare(**external_arguments(workspace), runtime=runtime)
    assert not plan["can_execute"]
    assert any("p2s-configuration-incompatible" in b and identifier in b for b in plan["blockers"])
    with pytest.raises(core.PrerequisiteError, match="plan-blocked"):
        execute(plan, workspace, runtime)
    assert not runtime.writes and not runtime.blobs


def gateway_route_review_fixture(workspace, single_writer=False):
    runtime = Runtime()
    identifier = existing_gateway(runtime)
    gateway = runtime.resources[identifier]
    gateway.update(location="westeurope", etag='"reviewed-etag"', tags={"shared": "retain"},
                   identity={"type": "SystemAssigned", "principalId": MEMBER, "tenantId": TENANT})
    gateway["properties"].update(
        enableBgp=False, activeActive=False, vpnGatewayGeneration="Generation2",
        sku={"name": "VpnGw2AZ", "tier": "VpnGw2AZ", "capacity": 2},
        bgpSettings={"asn": 65515, "peerWeight": 0, "bgpPeeringAddresses": []},
        enableDnsForwarding=True, resourceGuid=GROUP,
        customRoutes={"addressPrefixes": ["172.16.0.0/18", "10.42.0.0/24"]},
        gatewayDefaultSite=None, natRules=[], allowRemoteVnetTraffic=True)
    gateway["properties"]["ipConfigurations"][0].update(name="retained-ip", etag='"ip-etag"')
    gateway["properties"]["ipConfigurations"][0]["properties"].update(
        provisioningState="Succeeded", privateIPAllocationMethod="Dynamic",
        publicIPAddress={"id": HUB_RG + "/providers/microsoft.network/publicipaddresses/shared-pip"})
    runtime.resources[HUB]["location"] = gateway["location"]
    args = external_arguments(workspace)
    args["bootstrap_config"]["dev_vnet_cidr"] = "172.18.64.0/18"
    runtime.resources[COMMON_VNET]["properties"]["addressSpace"]["addressPrefixes"] = ["172.18.64.0/18"]
    if single_writer:
        args["bootstrap_config"]["coordination_mode"] = "single-writer"
        proof = {"repository": "https://github.com/reviewed/private",
                 "ref": "refs/heads/aifactory-initializer-lock", "sha": "a" * 40, "owner": FACTORY}
        args["context"].update(coordination={}, coordination_mode="provider", provider_serialization=proof)
        runtime.verify_provider_serialization = lambda actual: (
            None if actual == proof else pytest.fail("reservation changed"))
        runtime.blob = lambda *a, **k: pytest.fail("single-writer must never contact Blob")
    return runtime, identifier, args


def route_effect(plan):
    return next(effect for effect in plan["effects"] if effect["kind"] == "gateway-route-append")


def test_gateway_route_append_preview_frozen_exact_addition_and_retained_scope(workspace):
    runtime, identifier, args = gateway_route_review_fixture(workspace)
    original = copy.deepcopy(runtime.resources)
    plan = core.prepare(**args, runtime=runtime)
    effect = route_effect(plan)
    assert effect["before"] == original[identifier]
    assert effect["before_etag"] == original[identifier]["etag"]
    expected = copy.deepcopy(original[identifier])
    expected["properties"]["customRoutes"]["addressPrefixes"].append(args["bootstrap_config"]["dev_vnet_cidr"])
    assert effect["expected"] == expected
    assert effect["expected"]["location"] == "westeurope" != plan["target"]["location"]
    assert effect["ownership"] == "external-retain-never-enroll-or-delete"
    assert plan["bindings"]["network"]["gateway_reused_unchanged"] is False
    assert plan["bindings"]["network"]["gateway_route_append_required"] is True
    assert not effect["executable"] and not plan["can_execute"]
    assert core.GATEWAY_ROUTE_APPEND_LIMITATION + ":" + identifier in plan["blockers"]
    capability = plan["capabilities"]["existing_gateway_route_append"]
    assert capability["execution_supported"] is True
    assert capability["execution_coordination_modes"] == ["single-writer"]
    assert capability["provider_enforced_if_match"] is False
    command = next(command for command in plan["commands"] if command.get("resource_id") == identifier)
    assert command["method"] == "PUT" and command["executable"] is False
    assert "body" not in command  # Never advertise a lossy PUT or route-writing PATCH.
    assert command["precondition"]["exact_gateway_state_sha256"] == core.digest(original[identifier])
    assert command["precondition"]["provider_enforced_strong_if_match_required"] is True
    permission = next(scope for scope in plan["auth_scopes"] if scope.get("scope") == identifier)
    assert permission["write_actions"] == ["Microsoft.Network/virtualNetworkGateways/write"]
    assert permission["read_actions"] == ["Microsoft.Network/virtualNetworkGateways/read"]
    assert permission["ownership"] == effect["ownership"]
    with pytest.raises(core.PrerequisiteError, match="prerequisite-plan-blocked"):
        execute(plan, workspace, runtime)
    assert runtime.resources == original and not runtime.writes and not runtime.blobs
    assert not list(workspace[2].iterdir())


@pytest.mark.parametrize("single_writer", [False, True])
@pytest.mark.parametrize("prefixes", [
    ["172.16.0.0/18", "172.18.64.0/18", "10.42.0.0/24"],
    ["10.42.0.0/24", "172.16.0.0/18", "172.18.64.0/18"],
])
def test_gateway_route_already_present_noop_preserves_order_and_all_configuration(workspace, prefixes, single_writer):
    runtime, identifier, args = gateway_route_review_fixture(workspace, single_writer)
    gateway = runtime.resources[identifier]
    gateway["properties"]["customRoutes"]["addressPrefixes"] = prefixes
    gateway["properties"]["enableBgp"] = True  # Reuse does not rewrite BGP configuration.
    before = copy.deepcopy(gateway)
    plan = core.prepare(**args, runtime=runtime)
    assert plan["can_execute"], plan["blockers"]
    assert plan["bindings"]["network"]["gateway_reused_unchanged"] is True
    permission = next(scope for scope in plan["auth_scopes"] if scope.get("scope") == identifier)
    assert permission["write_actions"] == []
    assert permission["read_actions"] == ["Microsoft.Network/virtualNetworkGateways/read"]
    assert not any(effect["kind"] == "gateway-route-append" for effect in plan["effects"])
    assert execute(plan, workspace, runtime)["status"] == "succeeded"
    assert runtime.resources[identifier] == before
    assert not any(write[0] == "arm" and write[2] == identifier for write in runtime.writes)


@pytest.mark.parametrize("routes", [
    {"addressPrefixes": "172.16.0.0/18"},
    {"addressPrefixes": ["172.16.1.1/18"]},
    {"addressPrefixes": ["172.16.0.0/18", "172.16.0.0/18"]},
    {"addressPrefixes": [None]}, {"addressPrefixes": ["::/0"]}, {}, [],
])
def test_gateway_route_malformed_or_duplicate_inventory_fails_closed(workspace, routes):
    runtime, identifier, args = gateway_route_review_fixture(workspace)
    runtime.resources[identifier]["properties"]["customRoutes"] = routes
    with pytest.raises(core.PrerequisiteError):
        core.prepare(**args, runtime=runtime)
    assert not runtime.writes and not runtime.blobs


@pytest.mark.parametrize("routes", [None, {"addressPrefixes": []}, "absent"])
@pytest.mark.parametrize("single_writer", [False, True])
def test_gateway_route_empty_inventory_only_adds_exact_factory_route(workspace, routes, single_writer):
    runtime, identifier, args = gateway_route_review_fixture(workspace, single_writer)
    props = runtime.resources[identifier]["properties"]
    if routes == "absent":
        props.pop("customRoutes")
    else:
        props["customRoutes"] = routes
    plan = core.prepare(**args, runtime=runtime)
    assert plan["can_execute"] is single_writer
    assert route_effect(plan)["expected"]["properties"]["customRoutes"]["addressPrefixes"] == [
        args["bootstrap_config"]["dev_vnet_cidr"]]
    assert not runtime.writes and not runtime.blobs
    if single_writer:
        result = execute(plan, workspace, runtime)
        assert result["status"] == "succeeded", result.get("error")


def test_gateway_route_detail_get_must_match_subscription_inventory(workspace):
    runtime, identifier, args = gateway_route_review_fixture(workspace)
    original = runtime.arm

    def changed_get(method, resource, api, *args, **kwargs):
        status, headers, body = original(method, resource, api, *args, **kwargs)
        if method == "GET" and resource == identifier:
            body["tags"] = {"changed-during-discovery": "yes"}
        return status, headers, body

    runtime.arm = changed_get
    with pytest.raises(core.PrerequisiteError, match="existing-gateway-inventory-changed"):
        core.prepare(**args, runtime=runtime)
    assert not runtime.writes and not runtime.blobs


@pytest.mark.parametrize("mutation,blocker", [
    ("bgp", "bgp-review-required"), ("pending", "pending-configuration"),
    ("pending-ip", "pending-configuration"), ("malformed-etag", "valid-etag-required"),
    ("missing-etag", "valid-etag-required"),
])
def test_gateway_route_unready_configuration_blocks_with_exact_resource(workspace, mutation, blocker):
    runtime, identifier, args = gateway_route_review_fixture(workspace, single_writer=True)
    gateway = runtime.resources[identifier]
    if mutation == "bgp":
        gateway["properties"]["enableBgp"] = True
    elif mutation == "pending":
        gateway["properties"]["provisioningState"] = "Updating"
    elif mutation == "pending-ip":
        gateway["properties"]["ipConfigurations"][0]["properties"]["provisioningState"] = "Updating"
    elif mutation == "malformed-etag":
        gateway["etag"] = 'w/"invalid-case"'
    else:
        gateway.pop("etag")
    plan = core.prepare(**args, runtime=runtime)
    assert not plan["can_execute"]
    assert any(blocker + ":" + identifier in value for value in plan["blockers"])
    assert not runtime.writes and not runtime.blobs


@pytest.mark.parametrize("mutation,code", [
    ("etag", "etag-changed"), ("tags", "configuration-changed"),
    ("pool", "configuration-changed"), ("order", "configuration-changed"),
    ("subnet", "exact-subnet-mismatch"), ("id", "exact-scope-mismatch"),
    ("expected", "not-exact-addition"), ("body", "writable-body-changed"),
])
def test_gateway_route_independent_execution_guard_never_blindly_writes(workspace, mutation, code):
    runtime, identifier, args = gateway_route_review_fixture(workspace, single_writer=True)
    effect = route_effect(core.prepare(**args, runtime=runtime))
    current = runtime.resources[identifier]
    if mutation == "etag":
        current["etag"] = '"new-etag"'
    elif mutation == "tags":
        current["tags"]["another-factory"] = "retain"
    elif mutation == "pool":
        current["properties"]["vpnClientConfiguration"]["vpnClientAddressPool"]["addressPrefixes"] = ["192.168.0.0/24"]
    elif mutation == "order":
        current["properties"]["customRoutes"]["addressPrefixes"].reverse()
    elif mutation == "subnet":
        current["properties"]["ipConfigurations"][0]["properties"]["subnet"]["id"] = COMMON_VNET + "/subnets/GatewaySubnet"
    elif mutation == "id":
        current["id"] = identifier + "-other"
    elif mutation == "expected":
        effect["expected"]["tags"] = {}
    elif mutation == "body":
        effect["body"]["properties"]["customRoutes"]["addressPrefixes"].reverse()
    runtime.read_only = False
    runtime.serialized_provisioning = True
    with pytest.raises(core.PrerequisiteError, match=code):
        core._revalidate_gateway_route_review(runtime, effect, coordination_mode="single-writer",
                                              manual_writer_warning=core.GATEWAY_MANUAL_WRITER_WARNING)
    assert not runtime.writes and not runtime.blobs


def test_gateway_route_manual_plan_is_readonly_then_appends_once(workspace):
    runtime, identifier, args = gateway_route_review_fixture(workspace, single_writer=True)
    before = copy.deepcopy(runtime.resources)
    plan = core.prepare(**args, runtime=runtime)
    effect = route_effect(plan)
    assert plan["can_execute"], plan["blockers"]
    assert effect["executable"]
    assert core.GATEWAY_MANUAL_WRITER_WARNING in plan["warnings"]
    assert plan["governance"] == core.GATEWAY_MANUAL_WRITER_WARNING
    assert runtime.resources == before and not runtime.writes and not runtime.blobs
    assert not list(workspace[2].iterdir())
    command = next(command for command in plan["commands"] if command.get("resource_id") == identifier)
    assert command["body"] == effect["body"] and command["executable"]
    assert command["precondition"]["provider_enforced_strong_if_match_required"] is False
    assert command["precondition"]["manual_writer_warning"] == core.GATEWAY_MANUAL_WRITER_WARNING
    assert next(scope for scope in plan["auth_scopes"] if scope.get("scope") == identifier)["execution_supported"]
    original = runtime.arm
    last_gateway_get = []

    def checked_arm(method, resource, api, *positional, **kwargs):
        if resource == identifier:
            if method == "GET":
                last_gateway_get[:] = [copy.deepcopy(runtime.resources[identifier])]
            else:
                assert method == "PUT" and not kwargs.get("headers")
                assert last_gateway_get == [effect["before"]]
        return original(method, resource, api, *positional, **kwargs)

    runtime.arm = checked_arm
    result = execute(plan, workspace, runtime)
    assert result["status"] == "succeeded", result.get("error")
    assert result["bindings"]["network"]["gateway_route_append_verified"]
    assert core.read_result(state_dir=workspace[2], plan_id=plan["plan_id"]) == result
    assert not result["leases"] and not result["coordination"]
    writes = [write for write in runtime.writes if write[0] == "arm" and write[2] == identifier]
    assert len(writes) == 1 and writes[0][1] == "PUT" and writes[0][3] == effect["body"]
    assert runtime.resources[identifier]["properties"]["customRoutes"]["addressPrefixes"] == [
        "172.16.0.0/18", "10.42.0.0/24", "172.18.64.0/18"]
    refreshed = core.prepare(**args, runtime=runtime)
    assert not any(effect["kind"] == "gateway-route-append" for effect in refreshed["effects"])


@pytest.mark.parametrize("mode,warning,code", [
    (None, core.GATEWAY_MANUAL_WRITER_WARNING, "strong-if-match-unverified"),
    ("blob", core.GATEWAY_MANUAL_WRITER_WARNING, "strong-if-match-unverified"),
    ("provider", core.GATEWAY_MANUAL_WRITER_WARNING, "strong-if-match-unverified"),
    ("single-writer", None, "manual-writer-warning-required"),
    ("single-writer", "I hold a repository lock", "manual-writer-warning-required"),
])
def test_gateway_route_guard_requires_explicit_mode_and_exact_warning(workspace, mode, warning, code):
    runtime, _, args = gateway_route_review_fixture(workspace, single_writer=True)
    effect = route_effect(core.prepare(**args, runtime=runtime))
    with pytest.raises(core.PrerequisiteError, match=code):
        core._revalidate_gateway_route_review(runtime, effect, coordination_mode=mode,
                                              manual_writer_warning=warning)
    assert not runtime.writes and not runtime.blobs


@pytest.mark.parametrize("field", ["warnings", "governance"])
def test_gateway_route_manual_warning_is_rebuilt_not_caller_controlled(workspace, field):
    runtime, _, args = gateway_route_review_fixture(workspace, single_writer=True)
    plan = core.prepare(**args, runtime=runtime)
    plan[field] = [] if field == "warnings" else "distributed lock guaranteed"
    plan["plan_hash"] = core.digest({key: value for key, value in plan.items() if key != "plan_hash"})
    with pytest.raises(core.PrerequisiteError, match="live-state-or-plan-changed:" + field):
        execute(plan, workspace, runtime)
    assert not runtime.writes
    rejected = core.read_result(state_dir=workspace[2], plan_id=plan["plan_id"])
    assert rejected["status"] == "rejected" and not rejected["cloud_writes_started"]
    assert rejected["error"] == "prerequisite-live-state-or-plan-changed:" + field


@pytest.mark.parametrize("path,value", [
    (("futureProperty",), False),
    (("properties", "futureProperty"), {}),
    (("properties", "bgpSettings", "futureProperty"), []),
    (("properties", "vpnClientConfiguration", "futureProperty"), ""),
    (("properties", "customRoutes", "futureProperty"), None),
    (("properties", "sku", "capacity"), {}),
    (("properties", "inboundDnsForwardingEndpoint"), {}),
    (("properties", "ipConfigurations", 0, "properties", "privateIPAddress"), {}),
    (("properties", "ipConfigurations", 0, "properties", "privateIPAllocationMethod"), "Static"),
    (("properties", "vpnClientConfiguration", "radiusServers"), [{"radiusServerAddress": "10.0.0.1"}]),
    (("properties", "vpnClientConfiguration", "radiusServerAddress"), "10.0.0.1"),
    (("identity", "userAssignedIdentities"), []),
    (("properties", "natRules"), [{}]),
])
def test_gateway_route_unsupported_shapes_block_before_put(workspace, path, value):
    runtime, identifier, args = gateway_route_review_fixture(workspace, single_writer=True)
    node = runtime.resources[identifier]
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    plan = core.prepare(**args, runtime=runtime)
    assert not plan["can_execute"] and not route_effect(plan)["executable"]
    assert any(identifier in blocker for blocker in plan["blockers"])
    with pytest.raises(core.PrerequisiteError, match="plan-blocked"):
        execute(plan, workspace, runtime)
    assert not runtime.writes and not list(workspace[2].iterdir())


def test_gateway_route_writable_projection_retains_complete_known_configuration(workspace):
    runtime, identifier, args = gateway_route_review_fixture(workspace, single_writer=True)
    gateway = runtime.resources[identifier]
    gateway.update(name="corporate-gateway-not-generated", type="Microsoft.Network/virtualNetworkGateways",
                   extendedLocation={"name": "edge", "type": "EdgeZone"})
    gateway["identity"].update(type="SystemAssigned, UserAssigned", userAssignedIdentities={
        OWNED + "/providers/Microsoft.ManagedIdentity/userAssignedIdentities/retained":
            {"principalId": MEMBER, "clientId": GROUP}})
    props = gateway["properties"]
    props.update(enablePrivateIpAddress=False, disableIPSecReplayProtection=False,
                 inboundDnsForwardingEndpoint="10.40.0.253",
                 enableBgpRouteTranslationForNat=False, allowVirtualWanTraffic=False,
                 adminState="Enabled", resiliencyModel="SingleHomed",
                 autoScaleConfiguration={"bounds": {"min": 2, "max": 4}},
                 vNetExtendedLocationResourceId=HUB,
                 gatewayDefaultSite={"id": HUB_RG + "/providers/Microsoft.Network/localNetworkGateways/site"})
    props["bgpSettings"].update(bgpPeeringAddress="10.40.0.254", bgpPeeringAddresses=[{
        "ipconfigurationId": identifier + "/ipConfigurations/retained-ip",
        "customBgpIpAddresses": ["169.254.21.1"], "defaultBgpIpAddresses": ["10.40.0.254"],
        "tunnelIpAddresses": ["203.0.113.1"]}])
    props["ipConfigurations"][0]["properties"]["privateIPAddress"] = "10.40.0.254"
    props["natRules"] = [{
        "id": identifier + "/natRules/retained", "name": "retained", "etag": '"nat-etag"',
        "properties": {"provisioningState": "Succeeded", "type": "Static", "mode": "EgressSnat",
                       "ipConfigurationId": identifier + "/ipConfigurations/retained-ip",
                       "internalMappings": [{"addressSpace": "10.50.0.0/24", "portRange": "100"}],
                       "externalMappings": [{"addressSpace": "10.60.0.0/24", "portRange": "100"}]}}]
    policy_id = identifier + "/virtualNetworkGatewayPolicyGroups/retained"
    props["virtualNetworkGatewayPolicyGroups"] = [{
        "id": policy_id, "name": "retained", "properties": {"provisioningState": "Succeeded",
            "priority": 1, "isDefault": True, "policyMembers": [
                {"name": "member", "attributeType": "AADGroupId", "attributeValue": GROUP}]}}]
    vpn = props["vpnClientConfiguration"]
    vpn.update(vpnClientRootCertificates=[{"name": "root", "properties": {
        "publicCertData": "retained-public-certificate", "provisioningState": "Succeeded"}}],
        vpnClientRevokedCertificates=[{"name": "revoked", "properties": {"thumbprint": "retained-thumbprint"}}],
        vpnClientIpsecPolicies=[{"dhGroup": "DHGroup14", "ikeEncryption": "AES256", "ikeIntegrity": "SHA256",
            "ipsecEncryption": "AES256", "ipsecIntegrity": "SHA256", "pfsGroup": "PFS14",
            "saDataSizeKilobytes": 102400000, "saLifeTimeSeconds": 27000}],
        vngClientConnectionConfigurations=[{"name": "retained", "properties": {
            "provisioningState": "Succeeded", "virtualNetworkGatewayPolicyGroups": [{"id": policy_id}],
            "vpnClientAddressPool": {"addressPrefixes": ["172.30.1.0/24"]}}}])
    independently_projected = copy.deepcopy(gateway)
    for key in ("id", "name", "type", "etag"):
        independently_projected.pop(key)
    for key in ("principalId", "tenantId"):
        independently_projected["identity"].pop(key)
    for key in independently_projected["identity"]["userAssignedIdentities"]:
        independently_projected["identity"]["userAssignedIdentities"][key] = {}
    preserved = independently_projected["properties"]
    for key in ("provisioningState", "resourceGuid", "inboundDnsForwardingEndpoint"):
        preserved.pop(key)
    preserved["sku"].pop("capacity")
    preserved["ipConfigurations"][0].pop("etag")
    for key in ("provisioningState", "privateIPAddress"):
        preserved["ipConfigurations"][0]["properties"].pop(key)
    for key in ("defaultBgpIpAddresses", "tunnelIpAddresses"):
        preserved["bgpSettings"]["bgpPeeringAddresses"][0].pop(key)
    preserved["natRules"][0].pop("etag")
    preserved["natRules"][0]["properties"].pop("provisioningState")
    preserved["virtualNetworkGatewayPolicyGroups"][0]["properties"].pop("provisioningState")
    preserved["vpnClientConfiguration"]["vpnClientRootCertificates"][0]["properties"].pop("provisioningState")
    preserved["vpnClientConfiguration"]["vngClientConnectionConfigurations"][0]["properties"].pop("provisioningState")
    before_body = core._gateway_writable_body(gateway)
    assert before_body == independently_projected
    assert "capacity" not in before_body["properties"]["sku"]
    assert "privateIPAddress" not in before_body["properties"]["ipConfigurations"][0]["properties"]
    assert "principalId" not in before_body["identity"]
    assert before_body["identity"]["userAssignedIdentities"] == {
        OWNED + "/providers/Microsoft.ManagedIdentity/userAssignedIdentities/retained": {}}
    assert "defaultBgpIpAddresses" not in before_body["properties"]["bgpSettings"]["bgpPeeringAddresses"][0]
    expected = copy.deepcopy(before_body)
    expected["properties"]["customRoutes"]["addressPrefixes"].append("172.18.64.0/18")
    plan = core.prepare(**args, runtime=runtime)
    assert plan["can_execute"], plan["blockers"]
    assert route_effect(plan)["body"] == expected
    result = execute(plan, workspace, runtime)
    assert result["status"] == "succeeded", result.get("error")
    assert core._gateway_writable_body(runtime.resources[identifier]) == expected


@pytest.mark.parametrize("change", ["etag", "configuration"])
def test_gateway_route_last_get_detects_drift_after_locked_review(workspace, change):
    runtime, identifier, args = gateway_route_review_fixture(workspace, single_writer=True)
    plan = core.prepare(**args, runtime=runtime)
    original = runtime.arm

    def arm(method, resource, api, *positional, **kwargs):
        if method == "GET" and resource == identifier and not runtime.read_only:
            if change == "etag":
                runtime.resources[identifier]["etag"] = '"changed-after-review"'
            else:
                runtime.resources[identifier]["tags"]["another-writer"] = "must-retain"
        return original(method, resource, api, *positional, **kwargs)

    runtime.arm = arm
    result = execute(plan, workspace, runtime)
    assert result["status"] == "uncertain"
    assert result["error"] == "gateway-route-append-" + change + "-changed"
    assert core.read_result(state_dir=workspace[2], plan_id=plan["plan_id"]) == result
    assert not any(write[0] == "arm" and write[2] == identifier for write in runtime.writes)


@pytest.mark.parametrize("failure", ["lost-response", "http-412", "post-route", "post-config", "failed", "timeout"])
def test_gateway_route_failed_write_or_verification_is_durable_uncertain_no_retry(workspace, failure):
    runtime, identifier, args = gateway_route_review_fixture(workspace, single_writer=True)
    plan = core.prepare(**args, runtime=runtime)
    original = runtime.arm
    polls = []

    def arm(method, resource, api, *positional, **kwargs):
        status, headers, body = original(method, resource, api, *positional, **kwargs)
        if resource == identifier and method == "PUT":
            if failure in ("lost-response", "http-412"):
                raise core.PrerequisiteError("remote-request-uncertain" if failure == "lost-response"
                                             else "remote-request-failed-412")
            if failure == "post-route":
                runtime.resources[identifier]["properties"]["customRoutes"]["addressPrefixes"].reverse()
            elif failure == "post-config":
                runtime.resources[identifier]["tags"]["shared"] = "changed"
            else:
                runtime.resources[identifier]["properties"]["provisioningState"] = (
                    "Failed" if failure == "failed" else "Updating")
        if resource == identifier and method == "GET" and "pending" in polls:
            polls.append("get")
        if resource == identifier and method == "PUT":
            polls.append("pending")
        return status, headers, body

    runtime.arm = arm
    sleeps = []
    result = core.execute(plan, expected_plan_hash=plan["plan_hash"], state_dir=workspace[2], runtime=runtime,
                          acknowledge_exclusive_writer_governance=True, sleep=lambda seconds: sleeps.append(seconds))
    assert result["status"] == "uncertain" and result["reconciliation_required"]
    assert result["pending_effect"] == plan["effects"].index(route_effect(plan))
    assert result["pending_effect"] not in result["effects_completed"]
    assert not result["bindings"]["network"].get("gateway_route_append_verified")
    assert not result["leases"] and not result["coordination"]
    assert core.read_result(state_dir=workspace[2], plan_id=plan["plan_id"]) == result
    assert len([write for write in runtime.writes if write[0] == "arm" and write[2] == identifier]) == 1
    if failure == "timeout":
        assert len(sleeps) == len([item for item in polls if item == "get"]) == core.RESOURCE_PROVISIONING_POLLS == 480
        assert "provisioning-uncertain" in result["error"]
    before_retry = copy.deepcopy(runtime.writes)
    with pytest.raises((core.PrerequisiteError, FileExistsError)):
        execute(plan, workspace, runtime)
    assert runtime.writes == before_retry


def service_gateway_route_fixture(workspace):
    runtime, identifier, args = gateway_route_review_fixture(workspace, single_writer=True)
    gateway = runtime.resources[identifier]
    gateway["etag"] = 'W/"cf1ae4a8-170e-48e8-9428-13bcbeed068b"'
    gateway["properties"].update(
        packetCaptureDiagnosticState="None", isMigrateToCSES=False, isMigratedLegacySKU=False,
        blockUpgradeOfMigratedLegacyGateways=False,
        virtualNetworkGatewayMigrationStatus={"state": "None", "phase": "None", "errorMessage": ""},
        enableHighBandwidthVpnGateway=True,
        remoteVirtualNetworkPeerings=[{"id": HUB + "/virtualNetworkPeerings/spider"}], vpnStack="Classic")
    gateway["properties"]["vpnClientConfiguration"].update(radiusServers=[], vpnClientConnectionHealth={
        "vpnClientConnectionsCount": 1, "totalIngressBytesTransferred": 100, "totalEgressBytesTransferred": 200})
    return runtime, identifier, args


def test_gateway_service_shape_preserves_configuration_without_traffic_counters(workspace):
    runtime, identifier, args = service_gateway_route_fixture(workspace)
    before = copy.deepcopy(runtime.resources[identifier])
    plan = core.prepare(**args, runtime=runtime)
    assert plan["can_execute"], plan["blockers"]
    effect = route_effect(plan)
    assert effect["before_etag"] == before["etag"]
    assert core.GATEWAY_RESPONSE_EXTENSION_WARNING in plan["warnings"]
    assert effect["retained_response_extensions"] == list(core.GATEWAY_RESPONSE_EXTENSIONS)
    for key in (*core.GATEWAY_RESPONSE_EXTENSIONS, "enableHighBandwidthVpnGateway",
                "virtualNetworkGatewayMigrationStatus"):
        assert effect["body"]["properties"][key] == before["properties"][key]
    for snapshot in (effect["before"], effect["expected"], effect["body"]):
        assert "vpnClientConnectionHealth" not in snapshot["properties"]["vpnClientConfiguration"]
    assert runtime.resources[identifier] == before and not runtime.writes
    result = execute(plan, workspace, runtime)
    assert result["status"] == "succeeded", result.get("error")
    body = next(write[3] for write in runtime.writes if write[0] == "arm" and write[2] == identifier)
    assert body == effect["body"]
    assert body["properties"]["customRoutes"]["addressPrefixes"] == [
        "172.16.0.0/18", "10.42.0.0/24", "172.18.64.0/18"]


@pytest.mark.parametrize("etag", [
    '"opaque"', 'W/"opaque"', 'W/"cf1ae4a8-170e-48e8-9428-13bcbeed068b"',
])
def test_gateway_freshness_accepts_opaque_strong_and_weak_etags(workspace, etag):
    runtime, identifier, args = service_gateway_route_fixture(workspace)
    runtime.resources[identifier]["etag"] = etag
    plan = core.prepare(**args, runtime=runtime)
    assert plan["can_execute"], plan["blockers"]
    body = core._revalidate_gateway_route_review(
        runtime, route_effect(plan), coordination_mode="single-writer",
        manual_writer_warning=core.GATEWAY_MANUAL_WRITER_WARNING)
    assert body == route_effect(plan)["body"] and not runtime.writes
    runtime.resources[identifier]["etag"] = 'W/"new-token"'
    with pytest.raises(core.PrerequisiteError, match="etag-changed"):
        core._revalidate_gateway_route_review(
            runtime, route_effect(plan), coordination_mode="single-writer",
            manual_writer_warning=core.GATEWAY_MANUAL_WRITER_WARNING)


@pytest.mark.parametrize("etag", [
    None, "", "*", "unquoted", 'w/"wrong-case"', 'W/""', '"unterminated',
    'W/"has space"', '"embedded"quote"', 'W/"line\r\nbreak"', '"tab\t"',
])
def test_gateway_freshness_rejects_malformed_etags(workspace, etag):
    runtime, identifier, args = service_gateway_route_fixture(workspace)
    runtime.resources[identifier]["etag"] = etag
    plan = core.prepare(**args, runtime=runtime)
    assert not plan["can_execute"]
    assert "existing-gateway-valid-etag-required:" + identifier in plan["blockers"]
    assert not runtime.writes


def test_gateway_traffic_can_change_on_every_read_without_changing_the_plan(workspace):
    runtime, identifier, args = service_gateway_route_fixture(workspace)
    original_arm = runtime.arm
    original_collection = runtime.collection
    reads = []

    def traffic():
        reads.append(1)
        runtime.resources[identifier]["properties"]["vpnClientConfiguration"]["vpnClientConnectionHealth"] = {
            "vpnClientConnectionsCount": len(reads) % 3, "totalIngressBytesTransferred": len(reads) * 17,
            "totalEgressBytesTransferred": len(reads) * 29}

    def arm(method, resource, api, *positional, **kwargs):
        if resource == identifier and method == "GET":
            traffic()
        return original_arm(method, resource, api, *positional, **kwargs)

    def collection(resource, api):
        if resource.endswith("/virtualNetworkGateways"):
            traffic()
        return original_collection(resource, api)

    runtime.arm = arm
    runtime.collection = collection
    plan = core.prepare(**args, runtime=runtime)
    assert plan["can_execute"], plan["blockers"]
    fresh = core.prepare(**args, runtime=runtime)
    for key in ("effects", "observations", "commands", "preconditions"):
        assert plan[key] == fresh[key]
    result = execute(plan, workspace, runtime)
    assert result["status"] == "succeeded", result.get("error")
    assert len(reads) > 5
    assert len([write for write in runtime.writes if write[0] == "arm" and write[2] == identifier]) == 1


@pytest.mark.parametrize("path,value", [
    (("properties", "enableHighBandwidthVpnGateway"), False),
    (("properties", "blockUpgradeOfMigratedLegacyGateways"), True),
    (("properties", "vpnStack"), "changed"),
    (("properties", "remoteVirtualNetworkPeerings"), []),
    (("properties", "vpnClientConfiguration", "aadAudience"), "different-client"),
    (("properties", "futureWritableProperty"), True),
])
def test_gateway_traffic_normalization_never_hides_configuration_drift(workspace, path, value):
    runtime, identifier, args = service_gateway_route_fixture(workspace)
    plan = core.prepare(**args, runtime=runtime)
    gateway = runtime.resources[identifier]
    node = gateway
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    gateway["properties"]["vpnClientConfiguration"]["vpnClientConnectionHealth"]["totalIngressBytesTransferred"] += 1
    with pytest.raises(core.PrerequisiteError, match="configuration-changed"):
        core._revalidate_gateway_route_review(
            runtime, route_effect(plan), coordination_mode="single-writer",
            manual_writer_warning=core.GATEWAY_MANUAL_WRITER_WARNING)
    with pytest.raises(core.PrerequisiteError, match="live-state-or-plan-changed"):
        execute(plan, workspace, runtime)
    assert not runtime.writes


@pytest.mark.parametrize("path,value", [
    (("properties", "packetCaptureDiagnosticState"), "Capturing"),
    (("properties", "packetCaptureDiagnosticState"), {"status": "None"}),
    (("properties", "isMigrateToCSES"), True),
    (("properties", "isMigratedLegacySKU"), "false"),
    (("properties", "blockUpgradeOfMigratedLegacyGateways"), 0),
    (("properties", "virtualNetworkGatewayMigrationStatus", "state"), "InProgress"),
    (("properties", "virtualNetworkGatewayMigrationStatus", "phase"), "Prepare"),
    (("properties", "virtualNetworkGatewayMigrationStatus", "errorMessage"), "failed"),
    (("properties", "virtualNetworkGatewayMigrationStatus", "futureFlag"), True),
    (("properties", "remoteVirtualNetworkPeerings"), [{"id": "retained", "unknown": True}]),
    (("properties", "futureWritableProperty"), True),
])
def test_gateway_service_shapes_and_active_operations_fail_closed(workspace, path, value):
    runtime, identifier, args = service_gateway_route_fixture(workspace)
    node = runtime.resources[identifier]
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    plan = core.prepare(**args, runtime=runtime)
    assert not plan["can_execute"] and not route_effect(plan)["executable"]
    with pytest.raises(core.PrerequisiteError, match="plan-blocked"):
        execute(plan, workspace, runtime)
    assert not runtime.writes


@pytest.mark.parametrize("health", [
    None, [], {}, {"vpnClientConnectionsCount": True, "totalIngressBytesTransferred": 1,
                   "totalEgressBytesTransferred": 1},
    {"vpnClientConnectionsCount": 1, "totalIngressBytesTransferred": -1, "totalEgressBytesTransferred": 1},
    {"vpnClientConnectionsCount": 1, "totalIngressBytesTransferred": 1, "totalEgressBytesTransferred": 1,
     "unknownWritableFlag": True},
])
def test_gateway_health_unknown_fields_or_shapes_are_not_silently_discarded(workspace, health):
    runtime, identifier, args = service_gateway_route_fixture(workspace)
    runtime.resources[identifier]["properties"]["vpnClientConfiguration"]["vpnClientConnectionHealth"] = health
    with pytest.raises(core.PrerequisiteError, match="unsupported-client-health"):
        core.prepare(**args, runtime=runtime)
    assert not runtime.writes


@pytest.mark.parametrize("addresses", [[], ["172.31.240.2"], ["2001:db8::1"]])
def test_gateway_allocated_client_addresses_are_read_only_telemetry(workspace, addresses):
    runtime, identifier, args = service_gateway_route_fixture(workspace)
    gateway = runtime.resources[identifier]
    gateway["properties"]["vpnClientConfiguration"]["vpnClientConnectionHealth"]["allocatedIpAddresses"] = addresses
    before = copy.deepcopy(gateway)
    result = core._gateway_configuration(gateway)
    assert "vpnClientConnectionHealth" not in result["properties"]["vpnClientConfiguration"]
    assert gateway == before
    plan = core.prepare(**args, runtime=runtime)
    assert plan["can_execute"]
    assert not runtime.writes


@pytest.mark.parametrize("addresses", [None, "172.31.240.2", [True], ["invalid"], ["172.31.240.2", "172.31.240.2"]])
def test_gateway_allocated_client_addresses_reject_malformed_telemetry(workspace, addresses):
    runtime, identifier, _ = service_gateway_route_fixture(workspace)
    gateway = runtime.resources[identifier]
    gateway["properties"]["vpnClientConfiguration"]["vpnClientConnectionHealth"]["allocatedIpAddresses"] = addresses
    with pytest.raises(core.PrerequisiteError, match="unsupported-client-health"):
        core._gateway_configuration(gateway)
    assert not runtime.writes


def test_gateway_route_blocker_cannot_be_overridden_in_reviewed_plan(workspace):
    runtime, _, args = gateway_route_review_fixture(workspace)
    plan = core.prepare(**args, runtime=runtime)
    plan["blockers"] = []
    plan["can_execute"] = True
    plan["plan_hash"] = core.digest({key: value for key, value in plan.items() if key != "plan_hash"})
    with pytest.raises(core.PrerequisiteError, match="live-state-or-plan-changed:blockers"):
        execute(plan, workspace, runtime)
    assert not runtime.writes and not runtime.blobs
    rejected = core.read_result(state_dir=workspace[2], plan_id=plan["plan_id"])
    assert rejected["status"] == "rejected" and not rejected["cloud_writes_started"]


def test_existing_gateway_retained_on_other_effect_write_failure_and_uncertain_receipt(workspace):
    runtime, identifier, args = gateway_route_review_fixture(workspace)
    runtime.resources[identifier]["properties"]["customRoutes"]["addressPrefixes"].append(
        args["bootstrap_config"]["dev_vnet_cidr"])
    before = copy.deepcopy(runtime.resources[identifier])
    plan = core.prepare(**args, runtime=runtime)
    runtime.fail_write = lambda resource: resource == VAULT
    result = execute(plan, workspace, runtime)
    assert result["status"] == "uncertain" and result["error"] == "remote-request-uncertain"
    assert result["leases"] and result["reconciliation_required"]
    assert core.read_result(state_dir=workspace[2], plan_id=plan["plan_id"]) == result
    assert runtime.resources[identifier] == before
    assert len([write for write in runtime.writes if write[0] == "arm" and write[2] == VAULT]) == 1
    assert not any(write[0] == "arm" and write[2] == identifier for write in runtime.writes)


@pytest.mark.parametrize("mutation,code", [
    ("source", "source-changed"), ("register", "consumer-register-changed"),
    ("plan", "plan-hash-mismatch"), ("remote", "live-state-or-plan-changed"), ("expired", "review-expired"),
])
def test_drift_and_tampering_block_before_writes(workspace, mutation, code):
    runtime = Runtime()
    plan = core.prepare(**arguments(workspace), runtime=runtime)
    if mutation == "source":
        path = workspace[1] / core.SOURCE_FILES[0]
        path.write_bytes(path.read_bytes() + b"\n")
    elif mutation == "register":
        path = workspace[0] / "azurefactory" / "register.json"
        path.write_bytes(path.read_bytes() + b"\n")
    elif mutation == "plan":
        plan["effects"][0]["body"]["properties"]["enablePurgeProtection"] = False
    elif mutation == "remote":
        runtime.members[GROUP] = []
    else:
        plan["expires_at"] = 0
        plan["plan_hash"] = core.digest({k: v for k, v in plan.items() if k != "plan_hash"})
    with pytest.raises(core.PrerequisiteError, match=code):
        execute(plan, workspace, runtime)
    assert not runtime.writes and not runtime.blobs


def test_failure_retains_durable_uncertain_lease_and_no_retry(workspace):
    runtime = Runtime()
    plan = core.prepare(**arguments(workspace), runtime=runtime)
    runtime.fail_write = lambda _: True
    result = execute(plan, workspace, runtime)
    assert result["status"] == "uncertain" and result["reconciliation_required"]
    assert result["pending_effect"] == 0 and result["leases"] and runtime.leases
    assert json.loads((workspace[2] / (plan["plan_id"] + ".json")).read_text()) == result
    assert core.read_result(state_dir=workspace[2], plan_id=plan["plan_id"]) == result
    before = copy.deepcopy(runtime.writes)
    with pytest.raises(FileExistsError):
        execute(plan, workspace, runtime)
    assert runtime.writes == before


def test_changes_during_lock_acquisition_stop_cloud_resource_writes(workspace):
    runtime = Runtime()
    plan = core.prepare(**arguments(workspace), runtime=runtime)
    runtime.on_acquire = lambda: runtime.members.update({GROUP: []})
    result = execute(plan, workspace, runtime)
    assert result["status"] == "uncertain"
    assert result["error"] == "prerequisites-changed-before-lock"
    assert not runtime.writes


def test_no_cold_start_fake_success_or_separate_lock_account(workspace):
    runtime = Runtime()
    del runtime.resources[ACCOUNT]
    plan = core.prepare(**arguments(workspace), runtime=runtime)
    assert not plan["can_execute"]
    assert "canonical-common-adls-must-exist-before-distributed-prerequisites" in plan["blockers"]
    assert not any("/storageaccounts/" in e.get("id", "").lower() for e in plan["effects"])


def test_integrated_network_requires_common_first_and_preserves_ownership(workspace):
    runtime = Runtime()
    del runtime.resources[COMMON_VNET]
    args = arguments(workspace, setup_hub_access=True)
    args["context"].update(integrated_vnet_id=OWNED + "/providers/Microsoft.Network/virtualNetworks/common-vnet",
                           integrated_vnet_cidr="172.16.0.0/20")
    plan = core.prepare(**args, runtime=runtime)
    assert not plan["can_execute"]
    assert any("integrated-access-requires-common-network-first" in x for x in plan["blockers"])
    assert plan["bindings"]["network"]["owned"]


def test_external_no_access_intent_avoids_vpn_but_preserves_shared_dns_prerequisites(workspace):
    runtime = Runtime()
    plan = core.prepare(**external_arguments(workspace, setup=False), runtime=runtime)
    assert plan["can_execute"]
    assert not any("/virtualnetworkgateways/" in x.get("id", "").lower()
                   or "/bastionhosts/" in x.get("id", "").lower() for x in plan["effects"])
    assert any("/privatednszones/" in x.get("id", "").lower() for x in plan["effects"])
    assert plan["bindings"]["network"]["mode"] == "external"


def test_bastion_is_owned_common_only_and_peering_is_explicit(workspace):
    runtime = Runtime()
    plan = core.prepare(**external_arguments(workspace), runtime=runtime)
    bastion = next(x for x in plan["effects"] if "/bastionHosts/" in x.get("id", ""))
    assert bastion["id"].startswith(OWNED)
    assert bastion["body"]["properties"]["virtualNetwork"]["id"] == COMMON_VNET
    assert bastion["body"]["sku"]["name"] == "Developer"
    peers = [x for x in plan["effects"] if "/virtualNetworkPeerings/" in x.get("id", "")]
    assert len(peers) == 2
    hub = next(x for x in peers if x["id"].startswith(HUB))
    common = next(x for x in peers if x["id"].startswith(COMMON_VNET))
    assert hub["body"]["properties"]["allowGatewayTransit"] is True
    assert hub["ownership"] == "external-retain-never-enroll-or-delete"
    assert common["body"]["properties"]["useRemoteGateways"] is True
    assert common["ownership"] == "factory-owned"


def test_resource_provider_registration_is_reviewed_and_verified(workspace):
    runtime = Runtime()
    identifier = f"/subscriptions/{SUB}/providers/microsoft.keyvault"
    runtime.resources[identifier] = {"id": identifier, "registrationState": "NotRegistered"}
    plan = core.prepare(**arguments(workspace), runtime=runtime)
    assert plan["effects"][0]["kind"] == "provider-register"
    assert identifier in plan["lock_scopes"]
    result = execute(plan, workspace, runtime)
    assert result["status"] == "succeeded", result
    assert runtime.resources[identifier]["registrationState"] == "Registered"


def test_existing_gateway_requires_verified_private_dns_resolver(workspace):
    runtime = Runtime()
    identifier = existing_gateway(runtime)
    runtime.resources[HUB]["properties"]["dhcpOptions"]["dnsServers"] = ["10.40.0.11"]
    plan = core.prepare(**external_arguments(workspace), runtime=runtime)
    assert not plan["can_execute"]
    assert any("private-dns-resolver-unverified:" + identifier == x.split("existing-gateway-", 1)[-1]
               for x in plan["blockers"])


@pytest.mark.parametrize("explicit_group", [False, True])
@pytest.mark.parametrize("field,value,code", [
    ("isAssignableToRole", True, "cannot-be-role-assignable-or-dynamic"),
    ("groupTypes", ["DynamicMembership"], "cannot-be-role-assignable-or-dynamic"),
    ("securityEnabled", False, "must-be-nonmail-security-group"),
    ("mailEnabled", True, "must-be-nonmail-security-group"),
])
def test_role_assignable_or_dynamic_group_is_not_a_bootstrap_team(workspace, field, value, code, explicit_group):
    runtime = Runtime()
    runtime.groups[GROUP][field] = value
    with pytest.raises(core.PrerequisiteError, match=code):
        core.prepare(**arguments(workspace, **({"team_group_id": GROUP} if explicit_group else {})), runtime=runtime)
    assert not runtime.writes


@pytest.mark.parametrize("change,code", [
    (lambda args: args["context"]["coordination"].update(container="lake3"), "factory-common-factorymeta-required"),
    (lambda args: args["context"].update(source_payload_sha256="0" * 64), "reviewed-source-payload-required"),
    (lambda args: args["context"].update(owned_resource_group_ids=[OWNED, HUB_RG]), "owned-scope-subscription-mismatch"),
    (lambda args: args["bootstrap_config"].update(subscription_id=EXTERNAL), "registered-config-mismatch"),
    (lambda args: args["bootstrap_config"].update(legacy_launcher=True), "unknown-prerequisite-config-field"),
])
def test_scope_and_source_boundaries(workspace, change, code):
    runtime = Runtime()
    args = arguments(workspace)
    change(args)
    with pytest.raises(core.PrerequisiteError, match=code):
        core.prepare(**args, runtime=runtime)
    assert not runtime.writes and not runtime.blobs


def test_forbidden_scope_guards_remain_in_authoritative_enrollment_and_lifecycle():
    assert 'all(x.split("/")[2] == subscription for x in scopes)' in (LIB / "factory_enrollment.py").read_text()
    assert "writable-scope-subscription-mismatch" in (LIB / "factory_enrollment.py").read_text()
    assert "lock-subscription-mismatch" in (LIB / "factory_lifecycle.py").read_text()


foundation = core.hub_lock_foundation
BOOTSTRAP_IP = "8.8.4.4"


class FoundationRuntime(Runtime):
    def __init__(self):
        super().__init__()
        self.resources = {}
        self.operator = MEMBER
        self.available = True
        self.events = []
        self.etags = {}
        self.after_write = None

    def principal(self):
        return self.operator

    def az(self, *args):
        assert args[:3] == ("storage", "account", "check-name")
        return {"nameAvailable": self.available}

    def collection(self, identifier, api):
        if identifier.endswith("/providers/Microsoft.Authorization/roleAssignments"):
            return [copy.deepcopy(v) for k, v in self.resources.items()
                    if k.startswith(identifier.lower() + "/")]
        return super().collection(identifier, api)

    def arm(self, method, identifier, api, data=None, headers=None, allowed=(200,)):
        result = super().arm(method, identifier, api, data=data, headers=headers, allowed=allowed)
        if method != "GET":
            self.events.append(("arm", identifier))
            if "/roleassignments/" in identifier.lower():
                self.resources[identifier.lower()]["properties"]["scope"] = identifier.lower().split("/providers/microsoft.authorization/")[0]
            if self.after_write:
                self.after_write(identifier)
        return result

    def blob(self, method, blob=None, data=None, headers=None, allowed=(200,), query=""):
        if method == "HEAD":
            assert any(k.endswith("/containers/hub-locks") for k in self.resources)
            return 200, {}, None
        if method != "GET":
            self.events.append(("blob", blob, copy.deepcopy(headers)))
        if headers and headers.get("If-Match"):
            assert self.etags[blob] == headers["If-Match"]
        result = super().blob(method, blob, data=data, headers=headers, allowed=allowed, query=query)
        if method == "PUT" and not query and result[0] == 201:
            self.etags[blob] = '"' + str(len(self.events)) + '"'
            return result[0], {"etag": self.etags[blob]}, result[2]
        return result


def foundation_args(workspace, hub=HUB_RG):
    return {"source_root": workspace[1], "tenant_id": TENANT, "hub_resource_group_id": hub,
            "location": "swedencentral", "bootstrap_public_ipv4": BOOTSTRAP_IP,
            "expected_source_hash": foundation.source_fingerprint(workspace[1])["payload_sha256"]}


def foundation_execute(plan, workspace, runtime, **kwargs):
    return foundation.execute(plan, state_dir=workspace[2], expected_plan_hash=plan["plan_hash"],
                              acknowledge_initialization_governance=True, runtime=runtime,
                              sleep=lambda _: pytest.fail("unexpected wait"), **kwargs)


def provision_foundation(workspace, runtime, hub=HUB_RG):
    plan = foundation.prepare(**foundation_args(workspace, hub), runtime=runtime)
    result = foundation_execute(plan, workspace, runtime)
    assert result["status"] == "succeeded", result
    return result


def test_foundation_cold_start_real_plan_without_consumer_common_or_git(workspace):
    runtime = FoundationRuntime()
    shutil.rmtree(workspace[0])
    plan = foundation.prepare(**foundation_args(workspace), runtime=runtime)
    assert plan["can_execute"] and not runtime.writes and not runtime.blobs
    assert len(plan["effects"]) == 4  # RG, first account, private container, exact operator grant.
    assert plan["principal_id"] == MEMBER
    assert plan["source"]["published_ref_verified"] is False
    assert plan["private_transition_required"] and not plan["private_transition"]["automatic_network_changes"]
    assert not plan["capabilities"]["distributed_lock_before_initialization"]
    account = plan["effects"][1]["body"]
    assert account["kind"] == "StorageV2" and account["sku"] == {"name": "Standard_LRS"}
    assert account["properties"]["isHnsEnabled"] is False
    assert account["properties"]["networkAcls"] == {
        "defaultAction": "Deny", "bypass": "None", "ipRules": [{"value": BOOTSTRAP_IP, "action": "Allow"}]}
    result = foundation_execute(plan, workspace, runtime)
    assert result["status"] == "succeeded", result
    assert result["bootstrap_data_plane_verified"] and result["private_transition_required"]
    network_access = result["bootstrap_network_access"]
    assert network_access["account_id"] == result["coordination"]["account_id"]
    assert network_access["rule"] == {"value": BOOTSTRAP_IP, "action": "Allow"}
    assert network_access["added_by_this_execution"] is True
    assert network_access["rule_write_state"] == "verified-created"
    assert network_access["automatic_expiration"] is False and network_access["expires_at"] is None
    assert network_access["removal_authorized"] is False
    assert result["private_transition"]["status"] == "pending"
    assert not result["private_transition"]["writer_inventory_complete"]
    assert not result["private_transition"]["private_endpoint_verified"]
    assert not result["private_transition"]["private_dns_verified"]
    assert not result["private_transition"]["authenticated_private_path_verified"]
    assert all(result["coordination"]["account_id"] in instruction
               for instruction in result["private_transition"]["cleanup_instructions"]
               if "privateLinkServiceId" in instruction)
    assert not result["runtime_ready"] and not result["leases"] and not runtime.leases
    assert json.loads(Path(result["receipt_path"]).read_bytes()) == result
    assert not Path(result["initialization_guard_path"]).exists()
    role = next(v for k, v in runtime.resources.items() if "/roleassignments/" in k)
    assert role["properties"]["principalId"] == MEMBER
    assert role["properties"]["scope"].endswith("/containers/hub-locks")
    acquire = next(i for i, e in enumerate(runtime.events) if e[0] == "blob" and e[2].get("x-ms-lease-action") == "acquire")
    assert all(i < acquire for i, e in enumerate(runtime.events) if e[0] == "arm")
    assert foundation.lock_blob(HUB_RG) in runtime.blobs
    assert not any("factorymeta" in str(x) or "listKeys" in str(x) for x in runtime.events)


def test_foundation_stable_names_reuse_and_preserve_existing_lock(workspace):
    assert foundation.coordination(HUB_RG) == foundation.coordination(HUB_RG.upper())
    assert foundation.coordination(HUB_RG) != foundation.coordination(HUB_RG + "-different")
    runtime = FoundationRuntime()
    first = provision_foundation(workspace, runtime)
    blob = foundation.lock_blob(HUB_RG)
    runtime.blobs[blob] = b"existing-lock-metadata-retained"
    before = copy.deepcopy(runtime.resources)
    writes = len(runtime.writes)
    plan = foundation.prepare(**foundation_args(workspace), runtime=runtime)
    assert plan["effects"] == []
    result = foundation_execute(plan, workspace, runtime)
    assert result["status"] == "succeeded" and result["coordination"] == first["coordination"]
    assert runtime.resources == before and len(runtime.writes) == writes
    assert runtime.blobs[blob] == b"existing-lock-metadata-retained"
    assert result["bootstrap_network_access"]["added_by_this_execution"] is False
    assert result["bootstrap_network_access"]["rule_write_state"] == "reused-unchanged"
    assert result["bootstrap_network_access"]["rule_origin"] == "existing-rule-retained"
    assert result["bootstrap_network_access"]["rule"] == {"value": BOOTSTRAP_IP, "action": "Allow"}
    assert result["bootstrap_network_access"]["existing_rules_must_be_retained"]


@pytest.mark.parametrize("mutate", [
    lambda a: a["tags"].update({"aifactory.factory_id": FACTORY}),
    lambda a: a["tags"].update({"aifactory.hub_scope_sha256": "wrong"}),
    lambda a: a["properties"].update(isHnsEnabled=True),
    lambda a: a["properties"].update(allowSharedKeyAccess=True),
    lambda a: a["properties"].update(allowBlobPublicAccess=True),
    lambda a: a["properties"].update(supportsHttpsTrafficOnly=False),
    lambda a: a["properties"].update(minimumTlsVersion="TLS1_0"),
    lambda a: a["properties"]["networkAcls"].update(defaultAction="Allow"),
    lambda a: a["properties"]["networkAcls"].update(bypass="AzureServices"),
    lambda a: a["properties"]["networkAcls"].update(ipRules=[{"value": "1.1.1.1", "action": "Allow"}]),
])
def test_foundation_refuses_existing_security_ownership_and_network_conflicts(workspace, mutate):
    runtime = FoundationRuntime()
    result = provision_foundation(workspace, runtime)
    mutate(runtime.resources[result["coordination"]["account_id"]])
    before = copy.deepcopy(runtime.resources)
    writes = len(runtime.writes)
    plan = foundation.prepare(**foundation_args(workspace), runtime=runtime)
    assert not plan["can_execute"] and plan["blockers"]
    with pytest.raises(foundation.FoundationError, match="plan-blocked"):
        foundation_execute(plan, workspace, runtime)
    assert len(runtime.writes) == writes and runtime.resources == before


@pytest.mark.parametrize("ip", ["0.0.0.0", "10.0.0.1", "127.0.0.1", "8.8.4.0/24", "::1", "224.0.0.1", None, 134744072])
def test_foundation_requires_exact_explicit_global_ipv4(workspace, ip):
    args = foundation_args(workspace)
    args["bootstrap_public_ipv4"] = ip
    runtime = FoundationRuntime()
    with pytest.raises(foundation.FoundationError, match="public-ipv4-required"):
        foundation.prepare(**args, runtime=runtime)
    assert not runtime.writes


@pytest.mark.parametrize("registration", ["Unregistering", "Unavailable", None])
def test_foundation_missing_provider_preserves_blocker_without_dependent_cli(workspace, registration):
    class Unregistered(FoundationRuntime):
        def arm(self, method, identifier, api, **kwargs):
            if method == "GET" and identifier.lower().endswith("/providers/microsoft.storage"):
                return 200, {}, {"registrationState": registration}
            return super().arm(method, identifier, api, **kwargs)

        def az(self, *args):
            pytest.fail("Name availability must not mask missing Storage registration.")

    runtime = Unregistered()
    plan = foundation.prepare(**foundation_args(workspace), runtime=runtime)
    assert not plan["can_execute"]
    assert any(item.startswith("storage-provider-state-unavailable:") for item in plan["blockers"])
    assert runtime.writes == []
    with pytest.raises(foundation.FoundationError, match="plan-blocked"):
        foundation_execute(plan, workspace, runtime)
    assert runtime.writes == []


@pytest.mark.parametrize("registration", ["Registered", "NotRegistered", "Registering"])
def test_foundation_registers_only_missing_hub_provider_before_storage(workspace, registration):
    provider = f"/subscriptions/{EXTERNAL}/providers/Microsoft.Storage"
    runtime = FoundationRuntime()
    runtime.resources[provider.lower()] = {"id": provider, "registrationState": registration}
    calls = []
    native_az = runtime.az

    def az(*args):
        assert runtime.resources[provider.lower()]["registrationState"] == "Registered"
        assert args[-2:] == ("--subscription", EXTERNAL)
        calls.append(args)
        return native_az(*args)

    runtime.az = az
    plan = foundation.prepare(**foundation_args(workspace), runtime=runtime)
    assert plan["can_execute"], plan["blockers"]
    assert not runtime.writes
    provider_effects = [effect for effect in plan["effects"] if effect["kind"].startswith("provider-")]
    if registration == "Registered":
        assert not provider_effects and calls
    else:
        assert not calls
        assert provider_effects == [plan["effects"][0]]
        assert plan["effects"][0]["kind"] == ("provider-register" if registration == "NotRegistered" else "provider-wait")
        assert plan["commands"][0]["resource_id"] == provider + ("/register" if registration == "NotRegistered" else "")
        assert plan["commands"][0]["wait_for"] == "Registered"
        authority = next(item for item in plan["auth_scopes"] if item["scope"] == "/subscriptions/" + EXTERNAL)
        assert ("Microsoft.Storage/register/action" in authority["permissions"]) is (registration == "NotRegistered")
    with pytest.raises(foundation.FoundationError, match="initialization-governance-required"):
        foundation.execute(plan, state_dir=workspace[2], expected_plan_hash=plan["plan_hash"], runtime=runtime)
    assert not runtime.writes

    def sleep(_):
        assert registration == "Registering"
        assert not runtime.writes and not calls
        runtime.resources[provider.lower()]["registrationState"] = "Registered"

    result = foundation.execute(plan, state_dir=workspace[2], expected_plan_hash=plan["plan_hash"],
                                acknowledge_initialization_governance=True, runtime=runtime, sleep=sleep)
    assert result["status"] == "succeeded", result
    registrations = [item for item in runtime.writes if item[1] == "POST"]
    assert len(registrations) == (1 if registration == "NotRegistered" else 0)
    if registrations:
        assert registrations[0][2] == (provider + "/register").lower()
        assert runtime.writes[0] == registrations[0]
    assert calls and runtime.resources[provider.lower()]["registrationState"] == "Registered"
    assert not any("/subscriptions/" + SUB + "/" in item[2] for item in runtime.writes)
    rerun = foundation.prepare(**foundation_args(workspace), runtime=runtime)
    assert rerun["can_execute"] and not rerun["effects"]
    writes = len(runtime.writes)
    assert foundation_execute(rerun, workspace, runtime)["status"] == "succeeded"
    assert len(runtime.writes) == writes


@pytest.mark.parametrize("failure", ["denied", "lost-response", "timeout", "failed", "expired", "name-conflict"])
def test_foundation_registration_failure_never_proceeds_to_storage(workspace, monkeypatch, failure):
    provider = f"/subscriptions/{EXTERNAL}/providers/Microsoft.Storage"
    runtime = FoundationRuntime()
    runtime.resources[provider.lower()] = {"id": provider, "registrationState": "NotRegistered"}
    original_arm = runtime.arm

    def arm(method, identifier, api, **kwargs):
        if identifier.lower() == (provider + "/register").lower():
            if failure == "denied":
                raise core.enrollment.EnrollmentError("remote-request-failed-403")
            result = original_arm(method, identifier, api, **kwargs)
            if failure == "lost-response":
                raise core.enrollment.EnrollmentError("remote-request-uncertain")
            if failure in ("timeout", "expired", "failed"):
                runtime.resources[provider.lower()]["registrationState"] = "Failed" if failure == "failed" else "Registering"
            return result
        return original_arm(method, identifier, api, **kwargs)

    runtime.arm = arm
    runtime.available = failure != "name-conflict"
    plan = foundation.prepare(**foundation_args(workspace), runtime=runtime)
    assert plan["can_execute"] and not runtime.writes
    now = [foundation.time.time()]
    monkeypatch.setattr(foundation.time, "time", lambda: now[0])

    def sleep(_):
        if failure == "expired":
            now[0] = plan["expires_at"]

    result = foundation.execute(plan, state_dir=workspace[2], expected_plan_hash=plan["plan_hash"],
                                acknowledge_initialization_governance=True, runtime=runtime, sleep=sleep)
    assert result["status"] == "uncertain" and result["reconciliation_required"]
    assert result["error"] == {
        "denied": "remote-request-failed-403", "lost-response": "remote-request-uncertain",
        "timeout": "storage-provider-registration-uncertain", "failed": "storage-provider-registration-failed",
        "expired": "foundation-review-expired", "name-conflict": "deterministic-hub-account-name-unavailable",
    }[failure]
    assert all(item[1] == "POST" and item[2] == (provider + "/register").lower() for item in runtime.writes)
    assert not runtime.blobs
    assert Path(result["initialization_guard_path"]).exists()
    assert result["bootstrap_network_access"]["rule_write_state"] == "not-attempted"


def test_foundation_global_name_collision_does_not_pick_a_random_fallback(workspace):
    runtime = FoundationRuntime()
    runtime.available = False
    plan = foundation.prepare(**foundation_args(workspace), runtime=runtime)
    assert not plan["can_execute"]
    assert any("deterministic-hub-account-name-unavailable" in b for b in plan["blockers"])
    assert not runtime.writes


def test_foundation_needs_explicit_initialization_governance(workspace):
    runtime = FoundationRuntime()
    plan = foundation.prepare(**foundation_args(workspace), runtime=runtime)
    with pytest.raises(foundation.FoundationError, match="initialization-governance-required"):
        foundation.execute(plan, state_dir=workspace[2], expected_plan_hash=plan["plan_hash"], runtime=runtime)
    assert not runtime.writes and not runtime.blobs


def test_foundation_lost_account_write_persists_uncertainty_blocks_new_plan(workspace):
    runtime = FoundationRuntime()
    plan = foundation.prepare(**foundation_args(workspace), runtime=runtime)

    def lose_response(identifier):
        if "/storageaccounts/" in identifier:
            raise core.enrollment.EnrollmentError("remote-request-uncertain")

    runtime.after_write = lose_response
    result = foundation_execute(plan, workspace, runtime)
    assert result["status"] == "uncertain" and result["pending_effect"] == 1
    assert result["bootstrap_network_access"]["rule"] == {"value": BOOTSTRAP_IP, "action": "Allow"}
    assert result["bootstrap_network_access"]["added_by_this_execution"] is None
    assert result["bootstrap_network_access"]["rule_write_state"] == "submitted-outcome-unknown"
    assert result["private_transition"]["status"] == "pending"
    assert result["private_transition"]["cleanup_instructions"]
    assert Path(result["initialization_guard_path"]).exists()
    assert json.loads(Path(result["receipt_path"]).read_bytes()) == result
    assert not runtime.leases  # Cannot claim distributed protection during account creation.
    runtime.after_write = None
    fresh = foundation.prepare(**foundation_args(workspace), runtime=runtime)
    before = copy.deepcopy(runtime.writes)
    with pytest.raises(FileExistsError):
        foundation_execute(fresh, workspace, runtime)
    assert runtime.writes == before


def test_foundation_lock_conflict_retains_existing_lease_without_break(workspace):
    runtime = FoundationRuntime()
    provision_foundation(workspace, runtime)
    blob = foundation.lock_blob(HUB_RG)
    runtime.leases[blob] = "another-owner"
    plan = foundation.prepare(**foundation_args(workspace), runtime=runtime)
    result = foundation_execute(plan, workspace, runtime)
    assert result["status"] == "uncertain" and result["leases"]
    assert runtime.leases[blob] == "another-owner"
    assert Path(result["initialization_guard_path"]).exists()
    assert not any(e[0] == "blob" and e[2].get("x-ms-lease-action") == "break" for e in runtime.events)


def test_foundation_does_not_enable_public_path_on_existing_private_account(workspace):
    runtime = FoundationRuntime()
    initial = provision_foundation(workspace, runtime)
    props = runtime.resources[initial["coordination"]["account_id"]]["properties"]
    props["publicNetworkAccess"] = "Disabled"
    props["networkAcls"]["ipRules"] = []
    before = len(runtime.writes)
    plan = foundation.prepare(**foundation_args(workspace), runtime=runtime)
    assert plan["can_execute"] and not plan["private_transition_required"]
    result = foundation_execute(plan, workspace, runtime)
    assert result["status"] == "succeeded" and len(runtime.writes) == before
    assert result["private_transition"]["runner_reachability_verified"] is False


@pytest.mark.parametrize("change,code", [
    ("source", "source-changed"), ("principal", "live-state-or-plan-changed"),
    ("plan", "plan-hash-mismatch"), ("expired", "review-expired"),
])
def test_foundation_source_identity_and_plan_drift_stop_before_writes(workspace, change, code):
    runtime = FoundationRuntime()
    plan = foundation.prepare(**foundation_args(workspace), runtime=runtime)
    if change == "source":
        path = workspace[1] / foundation.SOURCE_FILES[0]
        path.write_bytes(path.read_bytes() + b"\n")
    elif change == "principal":
        runtime.operator = GROUP
    elif change == "plan":
        plan["effects"][0]["body"]["location"] = "eastus"
    else:
        plan["expires_at"] = 0
        plan["plan_hash"] = foundation.digest({k: v for k, v in plan.items() if k != "plan_hash"})
    with pytest.raises(foundation.FoundationError, match=code):
        foundation_execute(plan, workspace, runtime)
    assert not runtime.writes and not runtime.blobs


@pytest.mark.parametrize("hub_sub", [SUB, EXTERNAL])
def test_shared_standard_blob_coordinates_real_prerequisite_chain(workspace, hub_sub):
    hub = f"/subscriptions/{hub_sub}/resourcegroups/shared-hub"
    foundation_runtime = FoundationRuntime()
    result = provision_foundation(workspace, foundation_runtime, hub)
    runtime = Runtime()
    runtime.resources.update(copy.deepcopy(foundation_runtime.resources))
    del runtime.resources[ACCOUNT]  # Shared mode has NO factory-common storage dependency.
    args = external_arguments(workspace, setup=False)
    args["bootstrap_config"]["access_hub_subscription_id"] = hub_sub
    args["context"].update(coordination_mode="connectivity-hub", hub_resource_group_id=hub,
                           coordination=result["coordination"])
    plan = core.prepare(**args, runtime=runtime)
    assert plan["can_execute"], plan["blockers"]
    assert hub in plan["lock_scopes"] and hub not in plan["context"]["owned_resource_group_ids"]
    assert not any("factorymeta" in str(s) for s in plan["auth_scopes"])
    execution = execute(plan, workspace, runtime)
    assert execution["status"] == "succeeded", execution
    assert foundation.lock_blob(hub) in runtime.blobs
    assert execution["bindings"]["network"]["owned"] is False


def test_shared_coordination_cannot_be_factory_owned_or_wrong_hub(workspace):
    runtime = Runtime()
    args = external_arguments(workspace)
    args["context"].update(coordination_mode="connectivity-hub", hub_resource_group_id=OWNED,
                           coordination=foundation.coordination(OWNED))
    with pytest.raises(core.PrerequisiteError, match="must-not-be-factory-owned"):
        core.prepare(**args, runtime=runtime)
    args["context"].update(hub_resource_group_id=HUB_RG, coordination=foundation.coordination(HUB_RG + "-wrong"))
    with pytest.raises(core.PrerequisiteError, match="canonical-shared-hub-coordination-required"):
        core.prepare(**args, runtime=runtime)


def test_no_hub_cannot_silently_bypass_existing_core_leases(workspace):
    args = arguments(workspace)
    args["context"].pop("coordination")
    with pytest.raises(core.PrerequisiteError, match="exact-coordination-required"):
        core.prepare(**args, runtime=Runtime())


def test_foundation_real_cloud_transport_uses_exact_cached_oid_and_oauth_only():
    coords = foundation.coordination(HUB_RG)
    commands, requests = [], []

    def run(argv, **kwargs):
        commands.append(argv)
        assert kwargs["shell"] is False and kwargs["capture_output"] is True
        audience = argv[argv.index("--resource") + 1]
        claims = {"tid": TENANT, "oid": MEMBER, "aud": audience, "exp": core.time.time() + 3600}
        token = "header." + base64.urlsafe_b64encode(core.canonical(claims)).decode().rstrip("=") + ".opaque"
        return SimpleNamespace(returncode=0, stdout=core.canonical({"accessToken": token}))

    class Response:
        status = 200
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, limit):
            return b""

    class Opener:
        def open(self, request, **kwargs):
            requests.append(request)
            return Response()

    cloud = foundation.Cloud({"tenant_id": TENANT, "subscription_id": EXTERNAL}, coords,
                             command_runner=run, opener=Opener())
    assert cloud.principal() == MEMBER
    cloud.blob("HEAD")
    assert requests[0].full_url == coords["account_url"] + "/hub-locks?restype=container"
    assert requests[0].get_header("Authorization").startswith("Bearer ")
    assert all(argv[argv.index("--subscription") + 1] == EXTERNAL for argv in commands)
    assert not any("login" in argv or "listKeys" in argv for argv in commands)
    serialized = core.canonical({"coordinates": coords, "principal": cloud.principal()}).decode()
    assert "opaque" not in serialized and "accessToken" not in serialized


@pytest.mark.parametrize("registered", [False, True])
def test_foundation_full_real_cloud_prepare_execute_transport_chain(workspace, registered):
    transport = FoundationRuntime()
    provider = f"/subscriptions/{EXTERNAL}/providers/Microsoft.Storage"
    transport.resources[provider.lower()] = {"id": provider, "registrationState": "Registered" if registered else "NotRegistered"}
    requests = []
    coordinates = foundation.coordination(HUB_RG)

    def run(argv, **kwargs):
        assert argv[0] == "az" and kwargs["shell"] is False
        if argv[1:4] == ["storage", "account", "check-name"]:
            assert transport.resources[provider.lower()]["registrationState"] == "Registered"
            return SimpleNamespace(returncode=0, stdout=b'{"nameAvailable":true}')
        assert argv[1:3] == ["account", "get-access-token"]
        claims = {"tid": TENANT, "oid": MEMBER, "aud": argv[argv.index("--resource") + 1],
                  "exp": core.time.time() + 3600}
        token = "header." + base64.urlsafe_b64encode(core.canonical(claims)).decode().rstrip("=") + ".opaque"
        return SimpleNamespace(returncode=0, stdout=core.canonical({"accessToken": token}))

    class Response:
        def __init__(self, status, headers, value):
            self.status, self.headers = status, headers
            self.data = value if isinstance(value, bytes) else core.canonical(value) if value is not None else b""

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, limit):
            return self.data[:limit]

    class Opener:
        def open(self, request, **kwargs):
            parsed = urlsplit(request.full_url)
            method = request.get_method()
            requests.append((method, request.full_url))
            assert request.get_header("Authorization").startswith("Bearer ")
            assert parsed.scheme == "https" and not parsed.username and not parsed.password
            transport.read_only = method in ("GET", "HEAD")
            transport.serialized_provisioning = True
            data = core.enrollment.parse_json(request.data) if request.data else None
            if parsed.hostname == "management.azure.com":
                api = parse_qs(parsed.query)["api-version"][0]
                if parsed.path.lower().endswith("/roleassignments"):
                    return Response(200, {}, {"value": transport.collection(parsed.path, api)})
                return Response(*transport.arm(method, parsed.path, api, data=data, allowed=(200, 404)))
            assert parsed.hostname == urlsplit(coordinates["account_url"]).hostname
            assert parsed.path.startswith("/hub-locks")
            if method == "HEAD":
                return Response(*transport.blob("HEAD"))
            blob = unquote(parsed.path.removeprefix("/hub-locks/"))
            headers = {}
            for key, value in request.header_items():
                key = key.lower()
                if key.startswith("x-ms-") and key not in ("x-ms-version", "x-ms-date"):
                    headers[key] = value
                if key in ("if-match", "if-none-match"):
                    headers[{"if-match": "If-Match", "if-none-match": "If-None-Match"}[key]] = value
            return Response(*transport.blob(method, blob, data=data, headers=headers,
                                            query=("?" + parsed.query) if parsed.query else "",
                                            allowed=(200, 201, 412)))

    cloud = foundation.Cloud({"tenant_id": TENANT, "subscription_id": EXTERNAL}, coordinates,
                             command_runner=run, opener=Opener())
    plan = foundation.prepare(**foundation_args(workspace), runtime=cloud)
    assert plan["can_execute"] and not transport.writes
    result = foundation_execute(plan, workspace, cloud)
    assert result["status"] == "succeeded", result
    assert result["coordination"] == coordinates and result["bootstrap_data_plane_verified"]
    assert any(method == "HEAD" and url.endswith("hub-locks?restype=container") for method, url in requests)
    assert any(method == "PUT" and "?comp=lease" in url for method, url in requests)
    assert sum(method == "POST" and "/register?" in url for method, url in requests) == (0 if registered else 1)
    assert json.loads(Path(result["receipt_path"]).read_bytes()) == result


def test_foundation_resource_appearing_after_review_is_not_overwritten(workspace):
    runtime = FoundationRuntime()
    account = foundation.coordination(HUB_RG)["account_id"]
    plan = foundation.prepare(**foundation_args(workspace), runtime=runtime)
    foreign = {"id": account, "tags": {"foreign": "retain"}, "properties": {"isHnsEnabled": True}}

    def appeared(identifier):
        if identifier == HUB_RG:
            runtime.resources[account] = copy.deepcopy(foreign)

    runtime.after_write = appeared
    result = foundation_execute(plan, workspace, runtime)
    assert result["status"] == "uncertain"
    assert result["error"].startswith("foundation-resource-appeared-after-review:")
    assert runtime.resources[account] == foreign
    assert len(runtime.writes) == 1


def test_foundation_second_operator_grant_is_container_scoped_only(workspace):
    runtime = FoundationRuntime()
    first = provision_foundation(workspace, runtime)
    runtime.operator = GROUP
    plan = foundation.prepare(**foundation_args(workspace), runtime=runtime)
    assert len(plan["effects"]) == 1
    effect = plan["effects"][0]
    assert effect["body"]["properties"]["principalId"] == GROUP
    assert effect["id"].startswith(first["coordination"]["account_id"] + "/blobservices/default/containers/hub-locks/")
    result = foundation_execute(plan, workspace, runtime)
    assert result["status"] == "succeeded"


def test_foundation_lost_acquisition_retains_proposed_id_and_lease(workspace):
    runtime = FoundationRuntime()
    plan = foundation.prepare(**foundation_args(workspace), runtime=runtime)

    def lost():
        raise core.enrollment.EnrollmentError("remote-request-uncertain")

    runtime.on_acquire = lost
    result = foundation_execute(plan, workspace, runtime)
    assert result["status"] == "uncertain"
    assert result["lease_state"] == "proposed-acquisition-not-yet-confirmed"
    assert runtime.leases[foundation.lock_blob(HUB_RG)] == result["leases"][HUB_RG]
    assert json.loads(Path(result["receipt_path"]).read_bytes()) == result


def test_foundation_rbac_propagation_retries_only_authenticated_reads(workspace):
    class Propagating(FoundationRuntime):
        attempts = 0

        def blob(self, method, *args, **kwargs):
            if method == "HEAD":
                self.attempts += 1
                if self.attempts <= 2:
                    raise core.enrollment.EnrollmentError("remote-request-failed-403")
            return super().blob(method, *args, **kwargs)

    runtime, pauses = Propagating(), []
    plan = foundation.prepare(**foundation_args(workspace), runtime=runtime)
    result = foundation.execute(plan, state_dir=workspace[2], expected_plan_hash=plan["plan_hash"],
                                acknowledge_initialization_governance=True, runtime=runtime, sleep=pauses.append)
    assert result["status"] == "succeeded"
    assert pauses == [5, 5] and len(runtime.writes) == 4


def test_foundation_reuses_immutable_shared_account_location_for_another_factory_region(workspace):
    runtime = FoundationRuntime()
    first = provision_foundation(workspace, runtime)
    before = copy.deepcopy(runtime.resources)
    args = foundation_args(workspace)
    args["location"] = "eastus"
    plan = foundation.prepare(**args, runtime=runtime)
    assert plan["can_execute"] and plan["effects"] == []
    assert any("location is retained unchanged: swedencentral" in w for w in plan["warnings"])
    result = foundation_execute(plan, workspace, runtime)
    assert result["status"] == "succeeded" and result["coordination"] == first["coordination"]
    assert runtime.resources == before


def test_foundation_never_queries_children_of_known_absent_parents(workspace):
    class MissingParentRuntime(FoundationRuntime):
        def arm(self, method, identifier, api, **kwargs):
            if method == "GET":
                lower = identifier.lower()
                if "/roleassignments/" in lower:
                    parent = lower.split("/providers/microsoft.authorization/")[0]
                    assert parent in self.resources, "Azure can reject an absent role scope as InvalidScope"
                elif "/blobservices/" in lower:
                    parent = lower.split("/blobservices/")[0]
                    assert parent in self.resources
                elif "/storageaccounts/" in lower:
                    parent = lower.split("/providers/microsoft.storage/")[0]
                    assert parent in self.resources
            return super().arm(method, identifier, api, **kwargs)

    runtime = MissingParentRuntime()
    plan = foundation.prepare(**foundation_args(workspace), runtime=runtime)
    assert len([o for o in plan["observations"] if o.get("absence_derived_from_parent")]) == 3
    result = foundation_execute(plan, workspace, runtime)
    assert result["status"] == "succeeded", result


def test_foundation_reuses_equivalent_existing_noncanonical_container_role(workspace):
    runtime = FoundationRuntime()
    provision_foundation(workspace, runtime)
    canonical_id = next(k for k in runtime.resources if "/roleassignments/" in k)
    role = runtime.resources.pop(canonical_id)
    alternate = canonical_id.rsplit("/", 1)[0] + "/" + str(uuid4())
    role["id"] = alternate
    role["properties"]["principalId"] = role["properties"]["principalId"].upper()
    role["properties"]["roleDefinitionId"] = role["properties"]["roleDefinitionId"].upper()
    role["properties"]["scope"] = role["properties"]["scope"].upper()
    runtime.resources[alternate] = role
    before = copy.deepcopy(runtime.resources)
    plan = foundation.prepare(**foundation_args(workspace), runtime=runtime)
    assert plan["can_execute"] and not plan["effects"]
    assert foundation_execute(plan, workspace, runtime)["status"] == "succeeded"
    assert runtime.resources == before and canonical_id not in runtime.resources


def test_foundation_does_not_bypass_conditioned_existing_container_role(workspace):
    runtime = FoundationRuntime()
    provision_foundation(workspace, runtime)
    canonical_id = next(k for k in runtime.resources if "/roleassignments/" in k)
    role = runtime.resources.pop(canonical_id)
    alternate = canonical_id.rsplit("/", 1)[0] + "/" + str(uuid4())
    role["id"] = alternate
    role["properties"].update(condition="@Resource[Microsoft.Storage/storageAccounts/blobServices/containers:name] StringEquals 'restricted'",
                              conditionVersion="2.0")
    runtime.resources[alternate] = role
    plan = foundation.prepare(**foundation_args(workspace), runtime=runtime)
    assert not plan["can_execute"] and not plan["effects"]
    assert "hub-container-conditioned-role-requires-explicit-review:" + alternate in plan["blockers"]


@pytest.mark.parametrize("error,allowed", [("remote-request-failed-403", True),
                                          ("remote-request-failed-401", False),
                                          ("remote-request-uncertain", False)])
def test_foundation_new_grant_defers_only_known_authorization_propagation(workspace, error, allowed):
    runtime = FoundationRuntime()
    provision_foundation(workspace, runtime)
    runtime.operator = GROUP
    original = runtime.blob

    def inaccessible(method, *args, **kwargs):
        if method == "HEAD":
            raise core.enrollment.EnrollmentError(error)
        return original(method, *args, **kwargs)

    runtime.blob = inaccessible
    plan = foundation.prepare(**foundation_args(workspace), runtime=runtime)
    assert plan["can_execute"] is allowed
    if not allowed:
        assert any("bootstrap-entra-data-plane-unreachable:" in b and error in b for b in plan["blockers"])


def test_foundation_verifies_new_account_security_before_rbac_and_lease(workspace):
    runtime = FoundationRuntime()
    account = foundation.coordination(HUB_RG)["account_id"]

    def inject_unapproved_rule(identifier):
        if identifier == account:
            runtime.resources[account]["properties"]["networkAcls"]["resourceAccessRules"] = [
                {"resourceId": "/unapproved", "tenantId": TENANT}]

    runtime.after_write = inject_unapproved_rule
    plan = foundation.prepare(**foundation_args(workspace), runtime=runtime)
    result = foundation_execute(plan, workspace, runtime)
    assert result["status"] == "uncertain" and result["error"] == "hub-coordination-network-conflict"
    assert len(runtime.writes) == 2 and not runtime.leases
    assert not any("/roleassignments/" in w[2] for w in runtime.writes)


def test_shared_prerequisites_contend_on_exact_foundation_hub_lease(workspace):
    foundation_runtime = FoundationRuntime()
    result = provision_foundation(workspace, foundation_runtime)
    runtime = Runtime()
    runtime.resources.update(copy.deepcopy(foundation_runtime.resources))
    args = external_arguments(workspace, setup=False)
    args["context"].update(coordination_mode="connectivity-hub", hub_resource_group_id=HUB_RG,
                           coordination=result["coordination"])
    plan = core.prepare(**args, runtime=runtime)
    assert plan["can_execute"], plan["blockers"]
    physical_blob = foundation.lock_blob(HUB_RG)
    runtime.blobs[physical_blob] = b"retain"
    runtime.leases[physical_blob] = "foundation-writer"
    receipt = execute(plan, workspace, runtime)
    assert receipt["status"] == "uncertain" and receipt["error"] == "lease-already-present"
    assert runtime.leases[physical_blob] == "foundation-writer"
    assert not runtime.writes and runtime.blobs[physical_blob] == b"retain"


def test_shared_hub_coordinates_are_identical_for_gha_and_ado_factory_ids(workspace):
    shared_runtime = FoundationRuntime()
    result = provision_foundation(workspace, shared_runtime)
    runtime = Runtime()
    runtime.resources.update(copy.deepcopy(shared_runtime.resources))
    args = external_arguments(workspace, setup=False)
    args["context"].update(coordination_mode="connectivity-hub", hub_resource_group_id=HUB_RG,
                           coordination=result["coordination"])
    gha = core.prepare(**args, runtime=runtime)
    path = workspace[0] / "azurefactory" / "register.json"
    register = json.loads(path.read_bytes())
    factory = register["factories"][0]
    factory["id"] = GROUP
    factory["scale_sets"][0].update(id=MEMBER, orchestrator="ado")
    path.write_bytes(core.canonical(register))
    args["scope"].update(factory_id=GROUP, scale_set_id=MEMBER)
    runtime.resources[OWNED]["tags"].update({"aifactory.factory_id": GROUP, "aifactory.scaleset_id": MEMBER})
    ado = core.prepare(**args, runtime=runtime)
    assert gha["can_execute"] and ado["can_execute"]
    assert gha["context"]["coordination"] == ado["context"]["coordination"] == result["coordination"]
    assert HUB_RG in gha["lock_scopes"] and HUB_RG in ado["lock_scopes"]
    assert foundation.lock_blob(HUB_RG) == core.enrollment.lock_blob(HUB_RG)


def test_foundation_two_file_source_bundle_is_sufficient_without_common_or_git(workspace):
    source = workspace[1]
    for relative in set(core.SOURCE_FILES) - set(foundation.SOURCE_FILES):
        (source / relative).unlink()
    expected = foundation.source_fingerprint(source)
    code = (
        "import json,sys;from pathlib import Path;"
        "sys.path.insert(0,str(Path(sys.argv[1])/'bootstrap'/'lib'));"
        "import hub_lock_foundation as h;"
        "print(json.dumps(h.verify_source_snapshot(source_root=sys.argv[1],expected_payload_sha256=sys.argv[2])))"
    )
    result = REAL_SUBPROCESS_RUN([sys.executable, "-I", "-B", "-c", code, str(source), expected["payload_sha256"]],
                                 cwd=workspace[2], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == expected


@pytest.mark.parametrize("invalid", ["tenant", "principal", "audience", "expired"])
def test_foundation_native_cloud_rejects_mismatched_identity_and_token_claims(invalid):
    coords = foundation.coordination(HUB_RG)

    def run(argv, **kwargs):
        audience = argv[argv.index("--resource") + 1]
        claims = {"tid": TENANT, "oid": MEMBER, "aud": audience, "exp": core.time.time() + 3600}
        if audience == core.enrollment.STORAGE:
            if invalid == "tenant":
                claims["tid"] = EXTERNAL
            elif invalid == "principal":
                claims["oid"] = GROUP
            elif invalid == "audience":
                claims["aud"] = core.enrollment.ARM + "/"
            else:
                claims["exp"] = 1
        token = "header." + base64.urlsafe_b64encode(core.canonical(claims)).decode().rstrip("=") + ".secret-must-not-leak"
        return SimpleNamespace(returncode=0, stdout=core.canonical({"accessToken": token}))

    class Opener:
        def open(self, *args, **kwargs):
            pytest.fail("No HTTP request permitted after token validation fails")

    cloud = foundation.Cloud({"tenant_id": TENANT, "subscription_id": EXTERNAL}, coords,
                             command_runner=run, opener=Opener())
    with pytest.raises((foundation.FoundationError, core.enrollment.EnrollmentError)) as captured:
        cloud.principal()
    assert "secret-must-not-leak" not in str(captured.value)


def test_foundation_rehashed_plan_cannot_hide_pending_private_transition(workspace):
    runtime = FoundationRuntime()
    plan = foundation.prepare(**foundation_args(workspace), runtime=runtime)
    plan["private_transition_required"] = False
    plan["plan_hash"] = foundation.digest({k: v for k, v in plan.items() if k != "plan_hash"})
    with pytest.raises(foundation.FoundationError, match="live-state-or-plan-changed:private_transition_required"):
        foundation_execute(plan, workspace, runtime)
    assert not runtime.writes and not runtime.blobs


def private_dns_chains(plan):
    """Effect indexes of each private DNS zone's creates (the zone, then its VNet links), in plan order."""
    chains = {}
    for index, effect in enumerate(plan["effects"]):
        identifier = effect.get("id", "").lower()
        if "/privatednszones/" in identifier:
            chains.setdefault(identifier.split("/virtualnetworklinks/")[0], []).append(index)
    return list(chains.values())


class HeldDnsWrites(Runtime):
    """Counts private DNS PUTs in flight; the first `hold` of them wait until all `hold` are in flight together."""

    def __init__(self, hold):
        super().__init__()
        self.lock, self.barrier = threading.Lock(), threading.Barrier(hold, timeout=30)
        self.hold, self.started, self.inside, self.most = hold, 0, 0, 0
        self.on_dns_put = None

    def arm(self, method, identifier, api, data=None, headers=None, allowed=(200,)):
        if method != "PUT" or "/privatednszones/" not in identifier.lower():
            return super().arm(method, identifier, api, data, headers, allowed)
        with self.lock:
            self.started += 1
            self.inside += 1
            self.most = max(self.most, self.inside)
            held = self.started <= self.hold
        try:
            if held:
                self.barrier.wait()
            if self.on_dns_put:
                self.on_dns_put(identifier.lower())
            return super().arm(method, identifier, api, data, headers, allowed)
        finally:
            with self.lock:
                self.inside -= 1


def test_private_dns_zones_are_written_concurrently_within_the_worker_bound(workspace):
    workers = core.PRIVATE_DNS_WRITE_WORKERS
    runtime = HeldDnsWrites(workers)
    plan = core.prepare(**external_arguments(workspace, setup=False), runtime=runtime)
    chains = private_dns_chains(plan)
    assert workers == 8 and len(chains) == 59 and all(len(chain) == 3 for chain in chains)
    result = execute(plan, workspace, runtime)
    assert result["status"] == "succeeded", result
    assert runtime.most == workers
    assert result["effects_completed"] == list(range(len(plan["effects"])))
    assert "pending_effect" not in result and "pending_effects" not in result
    ids = [effect["id"].lower() for effect in plan["effects"]]
    written = [write[2] for write in runtime.writes if write[0] == "arm"]
    assert sorted(written) == sorted(ids)
    order = {identifier: position for position, identifier in enumerate(written)}
    for chain in chains:
        assert [order[ids[index]] for index in chain] == sorted(order[ids[index]] for index in chain)
    dns = sorted(index for chain in chains for index in chain)
    assert dns == list(range(dns[0], dns[-1] + 1)) and 0 < dns[0] and dns[-1] < len(ids) - 1
    assert max(order[ids[index]] for index in range(dns[0])) < min(order[ids[index]] for index in dns)
    assert max(order[ids[index]] for index in dns) < min(order[ids[index]] for index in range(dns[-1] + 1, len(ids)))


def test_each_concurrent_private_dns_write_is_durably_pending_before_its_put(workspace):
    runtime = HeldDnsWrites(core.PRIVATE_DNS_WRITE_WORKERS)
    plan = core.prepare(**external_arguments(workspace, setup=False), runtime=runtime)
    ids = [effect["id"].lower() for effect in plan["effects"]]
    remote, seen = "bootstrap/runs/" + plan["plan_id"] + ".json", []

    def durable(identifier):
        receipt, index = runtime.blobs[remote], ids.index(identifier)
        seen.append(index)
        assert index in receipt["pending_effects"] and index not in receipt["effects_completed"]
        assert receipt["stage_results"][0]["pending_effects"] == receipt["pending_effects"]
        assert "pending_effect" not in receipt

    runtime.on_dns_put = durable
    result = execute(plan, workspace, runtime)
    assert result["status"] == "succeeded", result
    assert sorted(seen) == sorted(index for chain in private_dns_chains(plan) for index in chain)


def test_a_failed_private_dns_write_stops_new_writes_and_leaves_only_it_pending(workspace, monkeypatch):
    monkeypatch.setattr(core, "PRIVATE_DNS_WRITE_WORKERS", 2)
    runtime = HeldDnsWrites(2)
    plan = core.prepare(**external_arguments(workspace, setup=False), runtime=runtime)
    ids = [effect["id"].lower() for effect in plan["effects"]]
    chains = private_dns_chains(plan)
    failing, finishing = chains[0][0], chains[1][0]
    failed = threading.Event()

    def lose_one_response(identifier):
        if identifier == ids[failing]:
            failed.set()
        else:
            failed.wait(10)
            threading.Event().wait(0.2)  # the failing worker stops new writes before this one completes

    runtime.on_dns_put = lose_one_response
    runtime.fail_write = lambda identifier: identifier == ids[failing]
    result = execute(plan, workspace, runtime)
    assert result["status"] == "uncertain" and result["error"] == "remote-request-uncertain"
    assert result["pending_effects"] == [failing] and "pending_effect" not in result
    assert result["effects_completed"] == [*range(failing), finishing]
    assert result["stage_results"] == [{"stage": "privileged-prerequisites", "status": "uncertain",
                                        "effects_completed": [*range(failing), finishing],
                                        "pending_effects": [failing]}]
    written = {write[2] for write in runtime.writes if write[0] == "arm"}
    assert written == {ids[index] for index in [*range(failing), finishing, failing]}
    assert core.read_result(state_dir=workspace[2], plan_id=plan["plan_id"]) == result


def test_concurrent_writers_share_one_cli_token_refresh(graph_transport):
    state, active, most = graph_transport, [], []
    original = state.cloud.command_runner

    def slow_cli(argv, **kwargs):
        active.append(argv)
        most.append(len(active))
        threading.Event().wait(0.05)
        try:
            return original(argv, **kwargs)
        finally:
            active.remove(argv)

    state.cloud.command_runner = slow_cli
    threads = [threading.Thread(target=state.cloud.token, args=(core.enrollment.ARM + "/",)) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert max(most) == 1 and len(state.commands) == 1


# aif-150 (2026-11-06): Graph answered 401 InvalidAuthenticationToken "Continuous access evaluation resulted in
# challenge with result: InteractionRequired" for the CLI's cached token, which the CLI keeps handing out. Only an
# interactive az login helps, so the stage names that instead of a bare graph-request-failed-401.
CAE_BODY = json.dumps({"error": {"code": "InvalidAuthenticationToken", "message": (
    "Continuous access evaluation resulted in challenge with result: InteractionRequired and code: "
    "TokenIssuedBeforeRevocationTimestamp")}}).encode()
CAE_HEADERS = {"WWW-Authenticate": 'Bearer realm="", error="insufficient_claims", claims="e30="'}


@pytest.mark.parametrize("body, headers", [(CAE_BODY, {}), (b"{}", CAE_HEADERS), (CAE_BODY, CAE_HEADERS)])
def test_a_cae_challenge_names_the_interactive_sign_in(graph_transport, body, headers):
    state = graph_transport
    state.status, state.error_body, state.error_headers = 401, body, headers
    with pytest.raises(core.PrerequisiteError, match="^graph-cae-sign-in-required$"):
        state.cloud.graph("GET", "groups")
    # The same revoked token is never sent twice.
    assert len(state.commands) == 2 and len(state.calls) == 1


def test_a_cae_challenge_on_a_write_names_the_sign_in_without_retry(graph_transport):
    state = graph_transport
    state.cloud.read_only = False
    state.status, state.error_body = 401, CAE_BODY
    with pytest.raises(core.PrerequisiteError, match="^graph-cae-sign-in-required$"):
        state.cloud.graph("POST", "groups", {"displayName": "reviewed"})
    assert len(state.commands) == 1 and len(state.calls) == 1


def test_a_plain_401_keeps_its_code(graph_transport):
    state = graph_transport
    state.status, state.error_body = 401, json.dumps({"error": {"code": "InvalidAuthenticationToken",
                                                                "message": "Access token has expired."}}).encode()
    with pytest.raises(core.PrerequisiteError, match="^graph-request-failed-401$"):
        state.cloud.graph("GET", "groups")
