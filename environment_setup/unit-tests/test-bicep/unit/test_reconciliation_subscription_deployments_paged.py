"""Offline: the subscription-scope deployment listing is read to its end by following nextLink, never as one page.

aif-156 (2026-12-06, video 11 Scenario 6, ADO pipelines-only run 2824, Prepare): reconciliation listed the
subscription's deployments with one GET and refused any nextLink with
reconciliation-complete-subscription-deployments-required. ARM answered page 1 with 61 deployments and a nextLink, so
the check could never pass in a busy subscription. Completeness now comes from fl.arm_listing following nextLink to
the end; a malformed page, a nextLink that leaves the same listing, a repeated nextLink or too many pages still fail
closed, and every row on every page must be terminal.
"""
import pytest

from .test_factory_lifecycle import fl
from .test_pipeline_lifecycle_reconciliation import (  # noqa: F401  (reconciliation is a fixture)
    reconciliation, fixture, install_native_evidence, reprepare)

SUBSCRIPTION = "/subscriptions/f0fe8b33-73bf-41e4-9997-e3920d793c06"
LISTING = SUBSCRIPTION + "/providers/Microsoft.Resources/deployments"
FIRST = fl.ARM + LISTING + "?api-version=2022-09-01"
CODE = "complete-listing-required"


def page_url(n, listing=LISTING, host=fl.ARM):
    return host + listing + "?api-version=2022-09-01&$skiptoken=page" + str(n)


def rows(count, state="Succeeded", start=0):
    return [{"id": LISTING + "/d" + str(start + i), "properties": {"provisioningState": state}} for i in range(count)]


class PagedCloud:
    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def request(self, method, url, audience, *args, **kwargs):
        assert method == "GET" and audience == fl.ARM
        self.calls.append(url)
        return 200, {}, self.pages[url]


def test_arm_listing_follows_next_link_to_the_end():
    cloud = PagedCloud({
        FIRST: {"value": rows(61), "nextLink": page_url(2)},
        page_url(2): {"value": rows(61, start=61), "nextLink": page_url(3)},
        page_url(3): {"value": rows(5, start=122)},
    })
    listed = fl.arm_listing(cloud, LISTING, "2022-09-01", CODE)
    assert len(listed) == 127
    assert cloud.calls == [FIRST, page_url(2), page_url(3)]


def test_arm_listing_accepts_a_next_link_whose_path_differs_only_in_case():
    cloud = PagedCloud({FIRST: {"value": rows(1), "nextLink": page_url(2, LISTING.lower())},
                        page_url(2, LISTING.lower()): {"value": rows(1, start=1), "nextLink": None}})
    assert len(fl.arm_listing(cloud, LISTING, "2022-09-01", CODE)) == 2


@pytest.mark.parametrize("second", [
    None, [], {"value": None}, {"value": {}}, {"rows": []}, "page"],
    ids=["null", "list", "null-value", "dict-value", "no-value", "string"])
def test_arm_listing_refuses_a_malformed_page(second):
    cloud = PagedCloud({FIRST: {"value": rows(1), "nextLink": page_url(2)}, page_url(2): second})
    with pytest.raises(ValueError, match=CODE):
        fl.arm_listing(cloud, LISTING, "2022-09-01", CODE)


@pytest.mark.parametrize("next_link", [
    page_url(2, host="https://management.azure.com.evil.example"),
    page_url(2, host="http://management.azure.com"),
    page_url(2, host="https://user@management.azure.com"),
    page_url(2, host="https://example.com"),
    page_url(2, listing=LISTING.replace("f0fe8b33", "00000000")),
    page_url(2, listing=SUBSCRIPTION + "/resources"),
    page_url(2, listing=SUBSCRIPTION + "/resourceGroups/rg/providers/Microsoft.Resources/deployments"),
    page_url(2, listing=LISTING + "/d0/operations"),
    LISTING + "?api-version=2022-09-01&$skiptoken=relative",
    42,
], ids=["lookalike-host", "http", "userinfo", "foreign-host", "other-subscription", "other-listing",
        "resource-group-listing", "child-listing", "relative", "not-a-string"])
def test_arm_listing_refuses_a_next_link_outside_the_same_listing(next_link):
    cloud = PagedCloud({FIRST: {"value": rows(1), "nextLink": next_link}})
    with pytest.raises(ValueError, match=CODE):
        fl.arm_listing(cloud, LISTING, "2022-09-01", CODE)
    assert cloud.calls == [FIRST]


def test_arm_listing_refuses_a_repeated_next_link():
    cloud = PagedCloud({FIRST: {"value": rows(1), "nextLink": page_url(2)},
                        page_url(2): {"value": rows(1), "nextLink": FIRST}})
    with pytest.raises(ValueError, match=CODE):
        fl.arm_listing(cloud, LISTING, "2022-09-01", CODE)


def test_arm_listing_refuses_an_unbounded_listing():
    pages = {FIRST: {"value": [], "nextLink": page_url(1)}}
    pages.update({page_url(n): {"value": [], "nextLink": page_url(n + 1)} for n in range(1, 200)})
    cloud = PagedCloud(pages)
    with pytest.raises(ValueError, match=CODE):
        fl.arm_listing(cloud, LISTING, "2022-09-01", CODE)
    assert len(cloud.calls) == fl.ARM_LISTING_PAGE_LIMIT


def paged_subscription_deployments(case, pages):
    """Serve the subscription deployment listing from pages keyed by page number; 1 is the first GET."""
    cloud = case[8]
    listing = "/subscriptions/" + case[4]["manifests"][0]["target"]["subscription_id"] \
        + "/providers/Microsoft.Resources/deployments"
    original, served = cloud.request, []

    def request(method, url, audience, *args, **kwargs):
        if "/providers/Microsoft.Resources/deployments?" in url and "/resourceGroups/" not in url:
            number = 1 if "$skiptoken=" not in url else int(url.rsplit("page", 1)[1])
            served.append(number)
            page = dict(pages[number])
            if page.get("nextLink") == "next":
                page["nextLink"] = page_url(number + 1, listing)
            return 200, {}, page
        return original(method, url, audience, *args, **kwargs)

    cloud.request = request
    return served


def test_reconciliation_accepts_a_complete_multi_page_subscription_deployment_listing(reconciliation, monkeypatch):
    case = fixture(reconciliation, 3)
    install_native_evidence(reconciliation, case, monkeypatch)
    served = paged_subscription_deployments(case, {
        1: {"value": rows(61), "nextLink": "next"},
        2: {"value": rows(61, "Failed", 61), "nextLink": "next"},
        3: {"value": rows(3, "Canceled", 122)},
    })
    reprepare(case)
    assert served == [1, 2, 3]


def test_reconciliation_refuses_a_running_deployment_on_a_later_page(reconciliation, monkeypatch):
    case = fixture(reconciliation, 3)
    install_native_evidence(reconciliation, case, monkeypatch)
    paged_subscription_deployments(case, {
        1: {"value": rows(61), "nextLink": "next"},
        2: {"value": rows(1, "Running", 61)},
    })
    with pytest.raises(ValueError, match="reconciliation-subscription-deployment-not-terminal"):
        reprepare(case)
    assert case[1].writes == []


@pytest.mark.parametrize("next_link", [
    page_url(2, host="https://example.com"),
    page_url(2, listing="/subscriptions/00000000-0000-0000-0000-000000000000/providers/Microsoft.Resources/deployments"),
], ids=["foreign-host", "other-subscription"])
def test_reconciliation_refuses_a_next_link_that_leaves_the_listing(reconciliation, monkeypatch, next_link):
    case = fixture(reconciliation, 3)
    install_native_evidence(reconciliation, case, monkeypatch)
    paged_subscription_deployments(case, {1: {"value": rows(61), "nextLink": next_link}})
    with pytest.raises(ValueError, match="reconciliation-complete-subscription-deployments-required"):
        reprepare(case)
    assert case[1].writes == []


def test_reconciliation_refuses_a_malformed_later_page(reconciliation, monkeypatch):
    case = fixture(reconciliation, 3)
    install_native_evidence(reconciliation, case, monkeypatch)
    paged_subscription_deployments(case, {1: {"value": rows(61), "nextLink": "next"}, 2: {"value": None}})
    with pytest.raises(ValueError, match="reconciliation-complete-subscription-deployments-required"):
        reprepare(case)
    assert case[1].writes == []
