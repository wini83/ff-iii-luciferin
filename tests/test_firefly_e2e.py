"""Exercise the public client against a disposable Firefly III instance."""

import asyncio
import os
from dataclasses import asdict
from datetime import date
from decimal import Decimal

import httpx
import pytest

from ff_iii_luciferin.api import FireflyClient
from ff_iii_luciferin.api.transaction_update import TransactionUpdate
from ff_iii_luciferin.domain.models import TxType

pytestmark = pytest.mark.e2e


def test_live_firefly_client() -> None:
    base_url = os.environ.get("FIREFLY_E2E_URL")
    token = os.environ.get("FIREFLY_E2E_TOKEN")
    if not base_url or not token:
        pytest.skip("Set FIREFLY_E2E_URL and FIREFLY_E2E_TOKEN to run E2E tests")
    assert base_url is not None and token is not None

    async def run() -> None:
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.api+json",
            "Content-Type": "application/vnd.api+json",
        }
        async with httpx.AsyncClient(base_url=base_url, headers=headers) as setup:
            category_response = await setup.post(
                "/api/v1/categories", json={"name": "E2E groceries"}
            )
            category_response.raise_for_status()
            category_id = int(category_response.json()["data"]["id"])

            account_response = await setup.post(
                "/api/v1/accounts",
                json={
                    "name": "E2E checking",
                    "type": "asset",
                    "account_role": "defaultAsset",
                },
            )
            assert account_response.is_success, account_response.text
            account_response.raise_for_status()
            account_id = account_response.json()["data"]["id"]

            ids = []
            for index in range(2):
                response = await setup.post(
                    "/api/v1/transactions",
                    json={
                        "apply_rules": False,
                        "transactions": [
                            {
                                "type": "withdrawal",
                                "date": "2025-01-15T12:00:00+00:00",
                                "amount": f"{index + 10}.00",
                                "description": f"E2E purchase {index}",
                                "source_id": account_id,
                                "destination_name": f"E2E shop {index}",
                                "category_id": str(category_id),
                            }
                        ],
                    },
                )
                assert response.is_success, response.text
                response.raise_for_status()
                ids.append(int(response.json()["data"]["id"]))

            savings_response = await setup.post(
                "/api/v1/accounts",
                json={
                    "name": "E2E savings",
                    "type": "asset",
                    "account_role": "savingAsset",
                },
            )
            assert savings_response.is_success, savings_response.text
            savings_id = int(savings_response.json()["data"]["id"])

            deposit_response = await setup.post(
                "/api/v1/transactions",
                json={
                    "apply_rules": False,
                    "transactions": [
                        {
                            "type": "deposit",
                            "date": "2025-01-15T12:00:00+00:00",
                            "amount": "12.00",
                            "description": "E2E incoming payment",
                            "source_name": "E2E payer",
                            "destination_id": str(savings_id),
                        }
                    ],
                },
            )
            assert deposit_response.is_success, deposit_response.text
            deposit_id = int(deposit_response.json()["data"]["id"])

        client = FireflyClient(base_url, token)
        try:
            about = await client.get_about()
            assert about.version

            categories = await client.fetch_categories(limit=1)
            assert any(item.id == category_id for item in categories)

            first = await client.get_transaction(ids[0])
            assert first.description == "E2E purchase 0"
            assert first.amount == Decimal("10.00")
            assert first.category is not None and first.category.id == category_id

            transactions = await client.fetch_transactions(
                page_size=1,
                start_date=date(2025, 1, 15),
                end_date=date(2025, 1, 15),
            )
            assert set(ids) <= {item.id for item in transactions}

            updated = await client.update_transaction(
                ids[0], TransactionUpdate(description="E2E updated", notes="verified")
            )
            assert updated.description == "E2E updated"
            assert updated.notes == "verified"
            assert (await client.get_transaction(ids[0])).description == "E2E updated"

            payee = await client.create_account(
                name="E2E replacement payee",
                account_type="expense",
                iban="GB98MIDL07009312345678",
            )
            assert payee.type == "expense"
            assert payee.iban == "GB98MIDL07009312345678"
            assert payee in await client.fetch_accounts(account_type="expense", limit=1)

            expected = asdict(updated)
            reassigned = await client.update_transaction(
                ids[0],
                TransactionUpdate(destination_id=payee.id),
                apply_rules=False,
                fire_webhooks=False,
            )
            assert reassigned.destination_account is not None
            assert reassigned.destination_account.id == payee.id
            expected["destination_account"] = asdict(reassigned.destination_account)
            assert asdict(reassigned) == expected
            assert asdict(await client.get_transaction(ids[0])) == expected

            baseline = asdict(await client.get_transaction(ids[0]))
            assert baseline.pop("reconciled") is False
            assert baseline["transaction_journal_id"] is not None

            for reconciled in (True, False):
                updated = await client.update_transaction(
                    ids[0],
                    TransactionUpdate(reconciled=reconciled),
                    apply_rules=False,
                    fire_webhooks=False,
                )
                persisted = await client.get_transaction(ids[0])
                for transaction in (updated, persisted):
                    actual = asdict(transaction)
                    assert actual.pop("reconciled") is reconciled
                    assert actual == baseline
            for tx_id, original_type, reconciled in (
                (ids[0], TxType.WITHDRAWAL, False),
                (ids[1], TxType.WITHDRAWAL, True),
                (deposit_id, TxType.DEPOSIT, False),
            ):
                if reconciled:
                    await client.update_transaction(
                        tx_id,
                        TransactionUpdate(reconciled=True),
                        apply_rules=False,
                        fire_webhooks=False,
                    )
                before = await client.get_transaction(tx_id)
                assert before.type == original_type
                assert before.reconciled is reconciled
                converted = await client.update_transaction(
                    tx_id,
                    TransactionUpdate(
                        type=TxType.TRANSFER,
                        source_id=int(account_id),
                        destination_id=savings_id,
                    ),
                    apply_rules=False,
                    fire_webhooks=False,
                )
                for transfer in (converted, await client.get_transaction(tx_id)):
                    assert transfer.type == TxType.TRANSFER
                    assert transfer.source_account is not None
                    assert transfer.source_account.id == int(account_id)
                    assert transfer.destination_account is not None
                    assert transfer.destination_account.id == savings_id
                    assert transfer.id == before.id
                    assert (
                        transfer.transaction_journal_id == before.transaction_journal_id
                    )
                    assert transfer.amount == before.amount
                    assert transfer.currency == before.currency
                    assert transfer.date == before.date
                    assert transfer.reconciled is reconciled
        finally:
            await client.close()

    asyncio.run(run())
