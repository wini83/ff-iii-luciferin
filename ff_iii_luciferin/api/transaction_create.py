from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ff_iii_luciferin.domain.models import TxType


@dataclass
class TransactionCreate:
    """Fields for creating one single-split Firefly III transaction.

    The amount is positive for all transaction types. Use existing Firefly III
    accounts, with their roles determined by the transaction type. An optional
    external ID records the source operation's identifier.
    """

    type: TxType
    date: date
    amount: Decimal
    description: str
    source_id: int
    destination_id: int
    currency_code: str | None = None
    category_id: int | None = None
    notes: str | None = None
    tags: list[str] | None = None
    external_id: str | None = None
