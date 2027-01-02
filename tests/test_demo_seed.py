"""Regression tests for the demo seeder's transaction lookup."""

import runpy
from pathlib import Path
from typing import Any

import pytest


def test_seed_restart_lists_all_transaction_types(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("FIREFLY_URL", "http://localhost")
    monkeypatch.setenv("FIREFLY_TOKEN", "test-token")
    script = Path(__file__).resolve().parents[1] / "scripts" / "demo" / "seed.py"
    main = runpy.run_path(str(script))["main"]

    records: dict[str, list[dict[str, Any]]] = {
        "/api/v1/categories": [],
        "/api/v1/accounts": [],
        "/api/v1/transactions": [],
    }

    def request(
        method: str, path: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        endpoint, _, query = path.partition("?")
        items = records[endpoint]
        if method == "GET":
            # Affected Firefly versions return an empty transaction list
            # unless the caller explicitly supplies the transaction type.
            if endpoint == "/api/v1/transactions" and "type=all" not in query:
                return {"data": []}
            return {"data": items, "links": {}}

        assert payload is not None
        record = {"id": str(len(items) + 1), "attributes": payload}
        items.append(record)
        return {"data": record}

    monkeypatch.setitem(main.__globals__, "request", request)
    main()
    assert "(6 newly created)" in capsys.readouterr().out
    main()
    assert "(0 newly created)" in capsys.readouterr().out
    transactions = records["/api/v1/transactions"]
    assert len(transactions) == 6
    assert {row["attributes"]["transactions"][0]["type"] for row in transactions} == {
        "withdrawal",
        "deposit",
        "transfer",
    }
