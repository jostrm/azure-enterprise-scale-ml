import json

import pytest

from azurefactory import AzureFactoryClient, ConfigError
from azurefactory.cli import EXIT_BLOCKED, EXIT_USAGE, main


SUB_A = "11111111-1111-4111-8111-111111111111"
SUB_B = "22222222-2222-4222-8222-222222222222"


def test_sdk_costs_preserves_explicit_scope_and_canonical_report(monkeypatch):
    calls = []
    report = {"status": "partial", "rows": [{"actual_cost": "0", "forecast_cost": None}],
              "totals": [{"currency": "SEK", "actual_cost": "0"},
                         {"currency": "USD", "actual_cost": "12.34"}]}

    def request(self, method, endpoint, **kwargs):
        calls.append((method, endpoint, kwargs["body"]))
        return report

    monkeypatch.setattr(AzureFactoryClient, "request", request)
    body = {"subscription_ids": [SUB_A, SUB_B], "month": "2026-10",
            "aifactory_folder": r"C:\consumer", "refresh": True,
            "rolling_days": 30, "include_foundry_resources": True}
    assert AzureFactoryClient(api_key="fixture").resource_group_costs(body) is report
    assert calls == [("POST", "/api/v1/monitoring/resource-group-costs", body)]


@pytest.mark.parametrize("body", [
    {}, {"subscription_ids": []}, {"subscription_ids": "all"},
    {"subscription_ids": ["all"]}, {"subscription_ids": [SUB_A, SUB_A]},
    {"subscription_ids": [SUB_A, SUB_A.upper()]},
    {"subscription_ids": [SUB_A], "tenant_id": SUB_B},
    {"subscription_ids": [SUB_A], "month": "2026-13"},
    {"subscription_ids": [SUB_A], "month": "2026-1"},
    {"subscription_ids": [SUB_A], "refresh": "true"},
    {"subscription_ids": [SUB_A], "rolling_days": 0},
    {"subscription_ids": [SUB_A], "rolling_days": 91},
    {"subscription_ids": [SUB_A], "rolling_days": "30"},
    {"subscription_ids": [SUB_A], "rolling_days": 30.0},
    {"subscription_ids": [SUB_A], "rolling_days": True},
    {"subscription_ids": [SUB_A], "include_foundry_resources": "true"},
    {"subscription_ids": [SUB_A], "include_foundry_resources": 1},
])
def test_sdk_costs_rejects_implicit_or_invalid_scope_before_transport(monkeypatch, body):
    def unexpected(*args, **kwargs):
        pytest.fail("Invalid or expanded scope must not reach HTTP transport")

    monkeypatch.setattr(AzureFactoryClient, "request", unexpected)
    with pytest.raises(ConfigError):
        AzureFactoryClient(api_key="fixture").resource_group_costs(body)


def test_cli_costs_uses_server_month_default_and_no_tenant_discovery(monkeypatch, capsys):
    calls = []

    def costs(self, body):
        calls.append(body)
        return {"status": "available", "rows": [], "totals": []}

    monkeypatch.setattr(AzureFactoryClient, "resource_group_costs", costs)
    assert main(["monitoring", "resource-group-costs", "--subscription", SUB_A]) == 0
    assert calls == [{"subscription_ids": [SUB_A]}]
    assert json.loads(capsys.readouterr().out)["status"] == "available"


@pytest.mark.parametrize("status", ["partial", "stale", "unavailable", "unauthorized"])
def test_cli_costs_preserves_incomplete_status_and_currency_buckets(monkeypatch, capsys, status):
    report = {"status": status, "rows": [], "totals": [
        {"currency": "USD", "actual_cost": "12.34", "forecast_cost": None},
        {"currency": "SEK", "actual_cost": "50", "forecast_cost": "75"}]}
    calls = []

    def costs(self, body):
        calls.append(body)
        return report

    monkeypatch.setattr(AzureFactoryClient, "resource_group_costs", costs)
    assert main(["monitoring", "resource-group-costs", "--subscription", SUB_A,
                 "--subscription", SUB_B, "--month", "2026-10", "--refresh",
                 "--folder", r"C:\consumer"]) == EXIT_BLOCKED
    assert calls == [{"subscription_ids": [SUB_A, SUB_B], "month": "2026-10",
                      "refresh": True, "aifactory_folder": r"C:\consumer"}]
    assert json.loads(capsys.readouterr().out) == report


def test_cli_costs_asks_for_the_rolling_window_and_foundry_resources_only_when_given(monkeypatch, capsys):
    report = {"status": "available", "rows": [], "totals": [],
              "rolling": {"days": 30, "period_start": "2026-09-08", "period_end": "2026-10-07"},
              "foundry_resources": {"status": "available", "count": 0}}
    calls = []

    def request(self, method, endpoint, **kwargs):
        calls.append((method, endpoint, kwargs["body"]))
        return report

    monkeypatch.setattr(AzureFactoryClient, "request", request)
    monkeypatch.setenv("AIFACTORY_API_KEY", "fixture")
    assert main(["monitoring", "resource-group-costs", "--subscription", SUB_A,
                 "--rolling-days", "30", "--include-foundry-resources"]) == 0
    # The report is printed as the API returned it, with its rolling and Foundry sections.
    assert json.loads(capsys.readouterr().out) == report
    assert main(["monitoring", "resource-group-costs", "--subscription", SUB_A, "--rolling-days", "90"]) == 0
    assert [body for _, _, body in calls] == [
        {"subscription_ids": [SUB_A], "rolling_days": 30, "include_foundry_resources": True},
        {"subscription_ids": [SUB_A], "rolling_days": 90}]


@pytest.mark.parametrize("days", ["0", "91"])
def test_cli_costs_refuses_a_window_the_api_does_not_offer_before_transport(monkeypatch, days):
    def unexpected(*args, **kwargs):
        pytest.fail("An unsupported window must not reach HTTP transport")

    monkeypatch.setattr(AzureFactoryClient, "request", unexpected)
    monkeypatch.setenv("AIFACTORY_API_KEY", "fixture")
    assert main(["monitoring", "resource-group-costs", "--subscription", SUB_A, "--rolling-days", days]) == EXIT_USAGE


def test_cli_costs_requires_selected_subscription():
    with pytest.raises(SystemExit) as exc:
        main(["monitoring", "resource-group-costs"])
    assert exc.value.code == 2
