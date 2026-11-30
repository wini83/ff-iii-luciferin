from dataclasses import dataclass

from ff_iii_luciferin.domain.models import TxType


@dataclass
class TransactionUpdate:
    """Fields accepted by ``FireflyClient.update_transaction()``.

    Supply at least one field. ``None`` means leave a field unchanged; an
    empty tag list removes all tags. A supplied tag list replaces the entire
    existing list rather than adding to it.

    Attributes:
        description: Replacement description.
        notes: Replacement notes; an empty string clears existing notes.
        tags: Complete replacement list of tag names.
        category_id: Firefly III category ID to assign.
        reconciled: True to reconcile, False to undo, None to leave unchanged.
        source_id: Firefly III account ID for the source of the transaction.
        destination_id: Firefly III account ID for the destination.
        type: Replacement transaction type. Changing the type requires both
            account IDs in the same update. For a transfer, use asset accounts.
    """

    description: str | None = None
    notes: str | None = None
    tags: list[str] | None = None
    category_id: int | None = None
    reconciled: bool | None = None
    source_id: int | None = None
    destination_id: int | None = None
    type: TxType | None = None
