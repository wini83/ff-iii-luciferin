"""Utility client for interacting with the Firefly III API."""

import logging
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time
from typing import Any, Literal

import httpx

from ff_iii_luciferin.api.errors import FireflyAPIError
from ff_iii_luciferin.api.transaction_create import TransactionCreate
from ff_iii_luciferin.api.transaction_update import TransactionUpdate
from ff_iii_luciferin.api.validators import (
    map_account,
    validate_response_about,
    validate_response_account_array,
    validate_response_account_balance,
    validate_response_category_array,
    validate_response_single_account,
    validate_response_single_tx,
    validate_response_transaction_array,
)
from ff_iii_luciferin.domain.models import (
    AccountBalance,
    SimplifiedAccount,
    SimplifiedCategory,
    SimplifiedTx,
    SystemInfo,
)
from ff_iii_luciferin.mappers.category_mapper import map_category
from ff_iii_luciferin.mappers.transaction_mapper import (
    TransactionMapResult,
    map_transaction,
)

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = httpx.Timeout(
    connect=10.0,
    read=60.0,
    write=30.0,
    pool=10.0,
)


class FireflyClient:
    """Async client for the supported Firefly III endpoints.

    Pass the instance root URL without ``/api/v1`` and a personal access
    token. Always call :meth:`close` when finished, typically in a ``finally``
    block. Listing methods return handwritten domain models; the generated
    OpenAPI transport models remain internal.

    Args:
        base_url: Firefly III instance root, for example
            ``https://firefly.example``. A trailing slash is accepted.
        token: Personal access token sent as a bearer token.
    """

    def __init__(self, base_url: str, token: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.api+json",
            "Content-Type": "application/vnd.api+json",
        }
        transport = httpx.AsyncHTTPTransport(retries=2)
        self._client = httpx.AsyncClient(
            headers=self.headers, timeout=DEFAULT_TIMEOUT, transport=transport
        )

    async def _request(self, method: str, url: str, **kwargs: Any) -> Any:
        try:
            response = await self._client.request(method, url, **kwargs)
            response.raise_for_status()
            try:
                return response.json()
            except ValueError as exc:
                raise FireflyAPIError(
                    "Failed to parse JSON response",
                    status_code=response.status_code,
                ) from exc

        except httpx.TimeoutException as exc:
            raise FireflyAPIError(f"Request timed out: {method.upper()} {url}") from exc
        except httpx.HTTPStatusError as exc:
            status_code = exc.response.status_code
            raise FireflyAPIError(
                f"HTTP error: {exc}", status_code=status_code
            ) from exc
        except httpx.RequestError as exc:
            raise FireflyAPIError(f"Request failed: {exc}") from exc

    async def close(self) -> None:
        """Release the underlying HTTP connections.

        Call this once after the final request. The client does not implement
        an async context manager.
        """
        await self._client.aclose()

    async def get_about(self) -> SystemInfo:
        """Read version and environment information from ``/api/v1/about``.

        Returns:
            System information. Individual fields may be ``None`` when Firefly
            III omits them.

        Raises:
            FireflyAPIError: The request fails or the response is invalid.
        """
        response = await self._request("get", f"{self.base_url}/api/v1/about")
        return validate_response_about(response)

    async def _iter_transaction_map_results(
        self,
        *,
        tx_type: str = "withdrawal",
        page_size: int = 1000,
        max_pages: int | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> AsyncIterator[TransactionMapResult]:
        """
        Iterate over mapped transaction results (domain or rejection reason).

        This is a low-level transport iterator:
        - performs HTTP requests
        - validates OpenAPI DTOs
        - maps DTO -> domain via mapper
        - yields TransactionMapResult
        """
        url = f"{self.base_url}/api/v1/transactions"

        params: dict[str, Any] = {
            "limit": page_size,
            "type": tx_type,
        }

        if start_date:
            params["start"] = start_date.isoformat()
        if end_date:
            params["end"] = end_date.isoformat()

        page = 1

        while True:
            if max_pages is not None and page > max_pages:
                break

            params["page"] = page
            logger.info(
                "Fetching Firefly transactions: page=%s, page_size=%s", page, page_size
            )
            try:
                response = await self._request("get", url, params=params)
            except FireflyAPIError as exc:
                if (
                    exc.status_code != 422
                    or page != 1
                    or start_date is None
                    or start_date != end_date
                ):
                    raise
                # Newer Firefly versions require the end to be strictly later
                # than the start, even for an inclusive single-day query.
                params = {**params, "end": f"{start_date.isoformat()}T23:59:59"}
                response = await self._request("get", url, params=params)
            data = validate_response_transaction_array(response)

            for tx_dto in data.data:
                yield map_transaction(tx_dto)
            logger.info(
                "Fetched page %s with %s transactions",
                page,
                len(data.data),
            )
            if not data.data:
                logger.warning("Empty page %s, stopping pagination", page)
                break
            if not data.links.next:
                break

            page += 1

    async def fetch_transactions(
        self,
        *,
        tx_type: str = "withdrawal",
        page_size: int = 1000,
        max_pages: int | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> list[SimplifiedTx]:
        """Fetch single-split transactions across Firefly III pages.

        Multipart groups and responses that cannot be mapped are logged and
        skipped. The result is therefore not guaranteed to contain every
        transaction group reported by Firefly III. Use
        ``fetch_transactions_with_stats`` to count those skipped groups.

        Args:
            tx_type: Firefly III transaction type filter. Defaults to
                ``"withdrawal"``. Use ``"deposit"`` or ``"transfer"`` for
                a single type, or ``"all"`` to request all types from the API.
                Only single-split withdrawals, deposits, and transfers can be
                returned as ``SimplifiedTx`` objects.
            page_size: Requested number of groups per API page.
            max_pages: Maximum pages to request, or ``None`` to follow
                pagination to the end.
            start_date: Inclusive start date sent to the API, if supplied.
            end_date: Inclusive end date sent to the API, if supplied.

        Returns:
            Successfully mapped transactions in API order.

        Raises:
            FireflyAPIError: A request fails or a page has an invalid schema.
        """
        transactions: list[SimplifiedTx] = []

        async for result in self._iter_transaction_map_results(
            tx_type=tx_type,
            page_size=page_size,
            max_pages=max_pages,
            start_date=start_date,
            end_date=end_date,
        ):
            if result.tx is not None:
                transactions.append(result.tx)
            elif result.reason == "multipart":
                logger.warning("Skipping multipart transaction")
            else:
                logger.error("Skipping invalid transaction")

        return transactions

    async def fetch_categories(
        self, limit: int = 1000, simplified: bool = False
    ) -> list[SimplifiedCategory]:
        """Fetch all categories across Firefly III pages.

        Args:
            limit: Requested number of categories per API page.
            simplified: Retained for compatibility; currently ignored. The
                method always returns ``SimplifiedCategory`` objects.

        Returns:
            Mapped categories in API order.

        Raises:
            FireflyAPIError: A request fails or the response is invalid.
        """
        url = f"{self.base_url}/api/v1/categories"
        params: dict[str, Any] = {"limit": limit}
        page = 1
        categories: list[SimplifiedCategory] = []

        while True:
            params["page"] = page
            response = await self._request("get", url, params=params)
            data = validate_response_category_array(response)
            categories.extend(map_category(category) for category in data.data)
            pagination = data.meta.pagination
            if pagination and pagination.current_page and pagination.total_pages:
                if pagination.current_page >= pagination.total_pages:
                    break
            elif not response.get("links", {}).get("next"):
                break
            page += 1
        return categories

    async def fetch_accounts(
        self,
        *,
        account_type: str | None = None,
        active: bool | None = None,
        limit: int = 50,
    ) -> list[SimplifiedAccount]:
        """Fetch all accounts matching the supplied filters across API pages.

        Args:
            account_type: Optional Firefly III type filter, such as `expense`.
            active: Filter by active status. With `None`, return both.
            limit: Requested number of accounts per page.

        Returns:
            Accounts in API order.

        Raises:
            FireflyAPIError: A request fails or the response is invalid.
        """
        url = f"{self.base_url}/api/v1/accounts"
        params: dict[str, Any] = {"limit": limit, "page": 1}
        if account_type is not None:
            params["type"] = account_type
        if active is not None:
            params["active"] = active

        accounts: list[SimplifiedAccount] = []
        while True:
            response = await self._request("get", url, params=params.copy())
            data = validate_response_account_array(response)
            accounts.extend(map_account(account) for account in data.data)
            pagination = data.meta.pagination
            if pagination and pagination.total_pages is not None:
                if params["page"] >= pagination.total_pages:
                    return accounts
            elif not (response.get("links") or {}).get("next"):
                return accounts
            params["page"] += 1

    async def get_account_balance(
        self, account_id: int, *, on_date: date
    ) -> AccountBalance:
        """Fetch the end-of-day balance of one account.

        Args:
            account_id: Firefly III account ID.
            on_date: Calendar date for the balance.

        Returns:
            Signed balance in the currency and calendar date reported by Firefly III.

        Raises:
            FireflyAPIError: The request fails, balance data is invalid or
                missing, or the response is for a different account or day.
        """
        url = f"{self.base_url}/api/v1/accounts/{account_id}"
        response = await self._request("get", url, params={"date": on_date.isoformat()})
        return validate_response_account_balance(response, account_id, on_date)

    async def create_account(
        self,
        *,
        name: str,
        account_type: Literal["expense", "revenue"],
        iban: str | None = None,
        account_number: str | None = None,
    ) -> SimplifiedAccount:
        """Create an expense or revenue account.

        Args:
            name: Account name.
            account_type: Use `expense` for payees or `revenue` for payers.
            iban: Optional international bank account number.
            account_number: Optional separate account number.

        Returns:
            The created account, including its Firefly III ID.

        Raises:
            FireflyAPIError: The request fails or the response is invalid.
            ValueError: The account type is unsupported.
        """
        if account_type not in {"expense", "revenue"}:
            raise ValueError("Account type must be expense or revenue.")
        payload = {"name": name, "type": account_type}
        if iban is not None:
            payload["iban"] = iban
        if account_number is not None:
            payload["account_number"] = account_number
        response = await self._request(
            "post", f"{self.base_url}/api/v1/accounts", json=payload
        )
        return validate_response_single_account(response)

    async def create_transaction(
        self,
        transaction: TransactionCreate,
        *,
        apply_rules: bool = False,
        fire_webhooks: bool = False,
        error_if_duplicate_hash: bool = True,
    ) -> SimplifiedTx:
        """Create a single-split transaction and return the stored result.

        Args:
            transaction: Fields for a withdrawal, deposit, or transfer. Date-only
                values are sent at midnight UTC. A timezone-aware datetime
                preserves its time and offset.
            apply_rules: Run Firefly III rules after creation.
            fire_webhooks: Trigger Firefly III webhooks after creation.
            error_if_duplicate_hash: Ask Firefly III to reject a matching
                transaction hash. This is not an idempotency key.

        Returns:
            The mapped transaction, including its assigned group ID.

        Raises:
            ValueError: Required fields are invalid.
            FireflyAPIError: The request fails or the stored result cannot be
                mapped. After a timeout, check Firefly before retrying.
        """
        if not transaction.amount.is_finite() or transaction.amount <= 0:
            raise ValueError("Transaction amount must be finite and positive.")
        if not transaction.description.strip():
            raise ValueError("Transaction description is required.")
        if any(
            type(account_id) is not int or account_id <= 0
            for account_id in (transaction.source_id, transaction.destination_id)
        ):
            raise ValueError("Transaction account IDs must be positive integers.")
        if transaction.source_id == transaction.destination_id:
            raise ValueError("Transaction accounts must be different.")
        if transaction.category_id is not None and (
            type(transaction.category_id) is not int or transaction.category_id <= 0
        ):
            raise ValueError("Transaction category ID must be a positive integer.")

        timestamp = transaction.date
        if not isinstance(timestamp, datetime):
            timestamp = datetime.combine(timestamp, time.min, tzinfo=UTC)
        if timestamp.utcoffset() is None:
            raise ValueError("Transaction datetime must include a timezone.")

        split: dict[str, Any] = {
            "type": transaction.type.value,
            "date": timestamp.isoformat(),
            "amount": format(transaction.amount, "f"),
            "description": transaction.description,
            "source_id": str(transaction.source_id),
            "destination_id": str(transaction.destination_id),
        }
        for field in ("currency_code", "notes", "tags", "external_id"):
            if (value := getattr(transaction, field)) is not None:
                split[field] = value
        if transaction.category_id is not None:
            split["category_id"] = str(transaction.category_id)

        response = await self._request(
            "post",
            f"{self.base_url}/api/v1/transactions",
            json={
                "apply_rules": apply_rules,
                "fire_webhooks": fire_webhooks,
                "error_if_duplicate_hash": error_if_duplicate_hash,
                "transactions": [split],
            },
        )
        return validate_response_single_tx(response)

    async def get_transaction(self, transaction_id: int) -> SimplifiedTx:
        """Fetch one single-split transaction by Firefly III group ID.

        Args:
            transaction_id: Firefly III transaction group ID.

        Returns:
            The mapped transaction.

        Raises:
            FireflyAPIError: The request or validation fails, or the group
                has multiple splits or cannot be mapped.
        """
        url = f"{self.base_url}/api/v1/transactions/{transaction_id}"

        response = await self._request("get", url)
        return validate_response_single_tx(response, transaction_id)

    async def update_transaction(
        self,
        transaction_id: int,
        update: TransactionUpdate,
        *,
        apply_rules: bool = True,
        fire_webhooks: bool = True,
    ) -> SimplifiedTx:
        """Update selected fields of a single-split transaction.

        Reads and validates the current single-split group before writing and
        targets its journal ID. This is not an atomic compare-and-set; concurrent
        changes and server-side rules may still affect the result.

        Firefly III rules and webhooks are enabled by default. Supplying
        ``tags`` replaces the full tag list; use ``build_add_tag_payload`` to
        preserve existing tags while adding one. The returned response must
        still be mappable as a single-split transaction.

        Args:
            transaction_id: Firefly III transaction group ID.
            update: Fields to change on the split, including its type and account
                IDs. Firefly III validates account types against the requested
                transaction type.
            apply_rules: Run Firefly III rules after the update.
            fire_webhooks: Trigger Firefly III webhooks after the update.

        Returns:
            The mapped transaction returned by Firefly III after the update.

        Raises:
            ValueError: No update field was supplied, or the type changes
                without both account IDs.
            FireflyAPIError: The request or validation fails, or the returned
                transaction cannot be mapped.
        """
        url = f"{self.base_url}/api/v1/transactions/{transaction_id}"
        split_update: dict[str, Any] = {}
        if update.description is not None:
            split_update["description"] = update.description
        if update.notes is not None:
            split_update["notes"] = update.notes
        if update.tags is not None:
            split_update["tags"] = list(update.tags)
        if update.category_id is not None:
            split_update["category_id"] = str(update.category_id)
        if update.reconciled is not None:
            split_update["reconciled"] = update.reconciled
        if update.source_id is not None:
            split_update["source_id"] = str(update.source_id)
        if update.destination_id is not None:
            split_update["destination_id"] = str(update.destination_id)
        if update.type is not None:
            split_update["type"] = update.type.value
        if not split_update:
            raise ValueError("Transaction update payload is empty.")
        current = await self.get_transaction(transaction_id)
        if current.transaction_journal_id is None:
            raise FireflyAPIError(
                f"Transaction {transaction_id} has no valid journal ID; update aborted"
            )
        if (
            update.type is not None
            and update.type != current.type
            and (update.source_id is None or update.destination_id is None)
        ):
            raise ValueError("Changing transaction type requires both account IDs.")
        split_update["transaction_journal_id"] = str(current.transaction_journal_id)
        payload = {
            "apply_rules": apply_rules,
            "fire_webhooks": fire_webhooks,
            "transactions": [split_update],
        }
        response_put = await self._request("put", url, json=payload)
        return validate_response_single_tx(response_put, transaction_id)
