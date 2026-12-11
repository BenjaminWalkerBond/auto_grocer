"""Tests that browser hash-capture failures are found and reported."""

import pytest

from auto_grocer.session_maintenance import primitives, self_healing
from auto_grocer.session_maintenance.run import _report_capture


class _Tab:
    def __init__(self, evaluate_result, elements=()):
        self.evaluate_result = evaluate_result
        self.elements = list(elements)
        self.selectors = []

    async def evaluate(self, script):
        return self.evaluate_result

    async def select_all(self, selector, timeout=0):
        self.selectors.append(selector)
        return self.elements


@pytest.mark.asyncio
async def test_xpath_all_fetches_tagged_matches():
    tab = _Tab(1, ["element"])

    assert await primitives.xpath_all(tab, "//input", timeout=0) == ["element"]
    assert tab.selectors[0].startswith("[data-ag-xpath-")


@pytest.mark.asyncio
async def test_xpath_all_no_match_is_quiet(capsys):
    assert await primitives.xpath_all(_Tab(0), "//input", timeout=0) == []
    assert capsys.readouterr().out == ""


@pytest.mark.asyncio
async def test_xpath_all_prints_a_failed_lookup(capsys):
    assert await primitives.xpath_all(_Tab("SyntaxError"), "//[", timeout=0) == []
    assert "XPath lookup failed" in capsys.readouterr().out


@pytest.mark.asyncio
async def test_self_healing_keeps_original_error(monkeypatch):
    class _Messages:
        def create(self, **kwargs):
            raise RuntimeError("credit balance is too low")

    class _Client:
        messages = _Messages()

    monkeypatch.setattr(self_healing, "client", _Client())

    async def _broken():
        raise ValueError("search box not found")

    with pytest.raises(ValueError, match="search box not found"):
        await self_healing.self_healing_call(_broken)


def test_targeted_capture_fails_without_requested_hash():
    assert not _report_capture({"cartEstimated": "h"}, "SelectPickupFulfillment", [])


def test_targeted_capture_succeeds_with_requested_hash():
    hashes = {"SelectPickupFulfillment": "h"}

    assert _report_capture(hashes, "SelectPickupFulfillment", ["later step failed"])


def test_full_walk_fails_when_a_step_failed():
    assert not _report_capture({"cartEstimated": "h"}, "", ["store change failed"])
    assert _report_capture({"cartEstimated": "h"}, "", [])
