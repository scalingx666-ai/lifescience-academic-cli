"""Live network tests. Opt in with PAPER_CLI_LIVE=1.

These are intentionally few and read-only; they assert the contract rather
than exact upstream content (which changes).
"""

import json
import os

import pytest

from paper_cli.cli import main

pytestmark = pytest.mark.skipif(
    os.environ.get("PAPER_CLI_LIVE") != "1",
    reason="set PAPER_CLI_LIVE=1 to run live network tests",
)


def _run(capsys, argv):
    code = main(argv)
    captured = capsys.readouterr()
    assert code == 0, captured.err
    payload = json.loads(captured.out)
    assert payload["ok"] is True
    return payload


def test_live_search_fast(capsys):
    payload = _run(capsys, ["search", "CRISPR base editing", "--source", "fast", "--limit", "2"])
    assert payload["data"]["results"]
    assert payload["meta"]["count"] >= 1
    assert any(src["status"] == "ok" for src in payload["meta"]["sources"])


def test_live_get_pmid(capsys):
    payload = _run(capsys, ["get", "PMID:26017442"])
    record = payload["data"]["results"][0]
    assert record["ids"]["pmid"] == "26017442"
    assert record["title"]


def test_live_fulltext_outline(capsys):
    payload = _run(capsys, ["fulltext", "PMC8371605", "--outline"])
    assert payload["data"]["outline"]
    assert payload["data"]["source"] in {"pmc", "europepmc"}
