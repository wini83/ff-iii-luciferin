from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import StrictBool, StrictStr, TypeAdapter, ValidationError

from ff_iii_luciferin.api.errors import FireflyAPIError
from ff_iii_luciferin.domain.models import (
    AccountBalance,
    SimplifiedAccount,
    SimplifiedTx,
    SystemInfo,
)
from ff_iii_luciferin.mappers.transaction_mapper import map_transaction
from ff_iii_luciferin.openapi.openapi_client.models.category_array import (
    CategoryArray,
)
from ff_iii_luciferin.openapi.openapi_client.models.meta import Meta
from ff_iii_luciferin.openapi.openapi_client.models.system_info import (
    SystemInfo as SystemInfoDTO,
)
from ff_iii_luciferin.openapi.openapi_client.models.transaction_array import (
    TransactionArray,
)
from ff_iii_luciferin.openapi.openapi_client.models.transaction_single import (
    TransactionSingle,
)


def validate_response_about(response: Any) -> SystemInfo:
    try:
        dto = SystemInfoDTO.model_validate(response)
    except ValidationError as exc:
        raise FireflyAPIError("Invalid response schema for system information") from exc
    if dto.data is None:
        raise FireflyAPIError("Missing data in system information response")
    return SystemInfo(
        version=dto.data.version,
        api_version=dto.data.api_version,
        php_version=dto.data.php_version,
        os=dto.data.os,
        driver=dto.data.driver,
    )


def validate_response_single_tx(
    response: Any, transaction_id: int | None = None
) -> SimplifiedTx:
    label = "transaction" if transaction_id is None else f"transaction {transaction_id}"
    try:
        dto = TransactionSingle.model_validate(response)
    except ValidationError as exc:
        raise FireflyAPIError(f"Invalid response schema for {label}") from exc
    map_result = map_transaction(dto.data)
    if isinstance(map_result.tx, SimplifiedTx):
        return map_result.tx
    if map_result.reason == "multipart":
        raise FireflyAPIError(f"{label.capitalize()} is multipart and not supported")
    raise FireflyAPIError(f"{label.capitalize()} could not be mapped (invalid DTO)")


def validate_response_transaction_array(response: Any) -> TransactionArray:
    try:
        dto = TransactionArray.model_validate(response)
        return dto
    except ValidationError as exc:
        raise FireflyAPIError("Invalid response schema for transaction array") from exc


def validate_response_category_array(response: Any) -> CategoryArray:
    try:
        dto = CategoryArray.model_validate(response)
        return dto
    except ValidationError as exc:
        raise FireflyAPIError("Invalid response schema for category array") from exc


@dataclass(slots=True)
class _AccountAttributes:
    # Firefly can return values outside the generated schema for unused
    # attributes, such as liability_type="creditcard".
    name: StrictStr
    type: StrictStr
    iban: StrictStr | None = None
    account_number: StrictStr | None = None
    active: StrictBool | None = True


@dataclass(slots=True)
class _AccountRead:
    type: StrictStr
    id: StrictStr
    attributes: _AccountAttributes


@dataclass(slots=True)
class _AccountArray:
    data: list[_AccountRead]
    meta: Meta


@dataclass(slots=True)
class _AccountSingle:
    data: _AccountRead


_ACCOUNT_ARRAY_ADAPTER = TypeAdapter(_AccountArray)
_ACCOUNT_SINGLE_ADAPTER = TypeAdapter(_AccountSingle)


def validate_response_account_array(response: Any) -> _AccountArray:
    try:
        dto: _AccountArray = _ACCOUNT_ARRAY_ADAPTER.validate_python(response)
        return dto
    except ValidationError as exc:
        raise FireflyAPIError("Invalid response schema for account array") from exc


def validate_response_single_account(response: Any) -> SimplifiedAccount:
    try:
        dto: _AccountSingle = _ACCOUNT_SINGLE_ADAPTER.validate_python(response)
    except ValidationError as exc:
        raise FireflyAPIError("Invalid response schema for account") from exc
    return map_account(dto.data)


def map_account(account: _AccountRead) -> SimplifiedAccount:
    try:
        account_id = int(account.id)
    except ValueError as exc:
        raise FireflyAPIError("Invalid account ID in Firefly III response") from exc
    attributes = account.attributes
    return SimplifiedAccount(
        id=account_id,
        name=attributes.name,
        type=attributes.type,
        iban=attributes.iban or None,
        account_number=attributes.account_number or None,
        active=attributes.active,
    )


@dataclass(slots=True)
class _AccountBalanceAttributes:
    currency_code: StrictStr
    current_balance_date: StrictStr
    current_balance: StrictStr | None = None


@dataclass(slots=True)
class _AccountBalanceResource:
    id: StrictStr
    attributes: _AccountBalanceAttributes


@dataclass(slots=True)
class _AccountBalanceResponse:
    data: _AccountBalanceResource


_ACCOUNT_BALANCE_ADAPTER = TypeAdapter(_AccountBalanceResponse)


def validate_response_account_balance(
    response: Any, account_id: int, on_date: date
) -> AccountBalance:
    try:
        data = _ACCOUNT_BALANCE_ADAPTER.validate_python(response).data
        returned_id = int(data.id)
        attributes = data.attributes
        reported_at = datetime.fromisoformat(attributes.current_balance_date)
        amount = (
            Decimal(attributes.current_balance)
            if attributes.current_balance is not None
            else None
        )
    except (ValidationError, ValueError, InvalidOperation) as exc:
        raise FireflyAPIError("Invalid response schema for account balance") from exc
    currency_code = attributes.currency_code.strip()
    if amount is None:
        raise FireflyAPIError("Missing account balance in Firefly III response")
    if not amount.is_finite() or not currency_code or reported_at.utcoffset() is None:
        raise FireflyAPIError("Invalid response schema for account balance")
    if returned_id != account_id:
        raise FireflyAPIError("Balance is for a different account")
    as_of = reported_at.date()
    if as_of != on_date:
        raise FireflyAPIError("Balance is for a different date")
    if reported_at.time().replace(microsecond=0) != time(23, 59, 59):
        raise FireflyAPIError("Balance is not for the end of the day")
    return AccountBalance(
        account_id=returned_id,
        amount=amount,
        currency_code=currency_code,
        as_of=as_of,
    )
