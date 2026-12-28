"""What the reader returns for one screenshot."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Optional

# Receiver types
PHONE, WALLET, ADDRESS, ACCOUNT, IBAN, CARD, UNKNOWN = (
    "phone", "wallet", "address", "account", "iban", "card", "unknown")


@dataclass
class Payment:
    amount: Optional[float] = None
    date: Optional[datetime] = None
    reference: Optional[str] = None
    sender_name: str = ""
    sender_account: Optional[str] = None
    receiver_name: str = ""
    receiver_account: Optional[str] = None
    receiver_type: str = UNKNOWN
    status: str = "unknown"          # successful, failed, unknown
    note: str = ""
    language: str = "en"             # en, ar
    # Field name -> reason. Empty means every important field was read safely.
    problems: dict = field(default_factory=dict)
    # Field name -> other values the reader saw, to offer on the review screen.
    options: dict = field(default_factory=dict)

    # Field name -> [x, y, w, h] in the original picture, to cover private numbers.
    boxes: dict = field(default_factory=dict)

    @property
    def needs_check(self) -> bool:
        return bool(self.problems)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["date"] = self.date.isoformat(" ", "minutes") if self.date else None
        d["needs_check"] = self.needs_check
        return d
