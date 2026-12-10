"""Exercise the public client against a disposable Firefly III instance in UTC."""

import asyncio
import os
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from uuid import uuid4

import httpx
import pytest

from ff_iii_luciferin.api import AccountBalance, FireflyClient, TransactionCreate
from ff_iii_luciferin.api.transaction_update import TransactionUpdate
from ff_iii_luciferin.domain.models import TxType

pytestmark = pytest.mark.e2e


@pytest.fixture
def firefly_credentials() -> tuple[str, str]:
    base_url = os.environ.get("FIREFLY_E2E_URL", "")
    token = os.environ.get("FIREFLY_E2E_TOKEN", "")
    if not base_url or not token:
        pytest.skip("Set FIREFLY_E2E_URL and FIREFLY_E2E_TOKEN to run E2E tests")
    return base_url, token


def test_live_firefly_client(firefly_credentials: tuple[str, str]) -> None:
    base_url, token = firefly_credentials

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
                    "currency_code": "EUR",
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
                                "currency_code": "EUR",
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

            for on_date, amount in (
                (date(2025, 1, 14), Decimal("0.00")),
                (date(2025, 1, 15), Decimal("-21.00")),
            ):
                balance = await client.get_account_balance(
                    int(account_id), on_date=on_date
                )
                assert balance == AccountBalance(
                    int(account_id), amount, "EUR", on_date
                )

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

            created = await client.create_transaction(
                TransactionCreate(
                    type=TxType.WITHDRAWAL,
                    date=date(2025, 1, 16),
                    amount=Decimal("12.34"),
                    description="E2E created purchase",
                    source_id=int(account_id),
                    destination_id=payee.id,
                    currency_code="EUR",
                    external_id=f"e2e:{uuid4()}",
                )
            )
            assert created.amount == Decimal("12.34")
            assert created.destination_account is not None
            assert created.destination_account.id == payee.id
            assert asdict(await client.get_transaction(created.id)) == asdict(created)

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
        finally:
            await client.close()

    asyncio.run(run())


@pytest.mark.parametrize(
    ("original_type", "reconciled"),
    [
        pytest.param(TxType.WITHDRAWAL, False, id="withdrawal"),
        pytest.param(TxType.WITHDRAWAL, True, id="reconciled-withdrawal"),
        pytest.param(TxType.DEPOSIT, False, id="deposit"),
    ],
)
def test_convert_transaction_to_transfer(
    firefly_credentials: tuple[str, str], original_type: TxType, reconciled: bool
) -> None:
    base_url, token = firefly_credentials

    async def run() -> None:
        client = FireflyClient(base_url, token)
        try:
            suffix = uuid4().hex
            async with httpx.AsyncClient(
                base_url=base_url, headers=client.headers
            ) as setup:
                account_ids = []
                for name in ("Source", "Destination"):
                    response = await setup.post(
                        "/api/v1/accounts",
                        json={
                            "name": f"E2E transfer {name} {suffix}",
                            "type": "asset",
                            "account_role": "defaultAsset",
                        },
                    )
                    assert response.is_success, response.text
                    account_ids.append(response.json()["data"]["id"])
                source_id, destination_id = account_ids

                if original_type == TxType.WITHDRAWAL:
                    accounts = {
                        "source_id": source_id,
                        "destination_name": f"E2E transfer payee {suffix}",
                    }
                else:
                    accounts = {
                        "source_name": f"E2E transfer payer {suffix}",
                        "destination_id": destination_id,
                    }
                response = await setup.post(
                    "/api/v1/transactions",
                    json={
                        "apply_rules": False,
                        "transactions": [
                            {
                                "type": original_type.value,
                                "date": "2025-01-15T12:00:00+00:00",
                                "amount": "12.00",
                                "description": f"E2E transfer conversion {suffix}",
                                **accounts,
                            }
                        ],
                    },
                )
                assert response.is_success, response.text
                tx_id = int(response.json()["data"]["id"])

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
                    source_id=int(source_id),
                    destination_id=int(destination_id),
                ),
                apply_rules=False,
                fire_webhooks=False,
            )
            for transfer in (converted, await client.get_transaction(tx_id)):
                assert transfer.type == TxType.TRANSFER
                assert transfer.source_account is not None
                assert transfer.source_account.id == int(source_id)
                assert transfer.destination_account is not None
                assert transfer.destination_account.id == int(destination_id)
                assert transfer.id == before.id
                assert transfer.transaction_journal_id == before.transaction_journal_id
                assert transfer.amount == before.amount
                assert transfer.currency == before.currency
                assert transfer.date == before.date
                assert transfer.reconciled is reconciled
        finally:
            await client.close()

    asyncio.run(run())
