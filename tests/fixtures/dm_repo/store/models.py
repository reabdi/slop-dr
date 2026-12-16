"""An invented shop's stored order."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Order:
    id: int
    total_cents: int

    def to_row(self) -> dict:
        return {"id": self.id, "total_cents": self.total_cents}

    @classmethod
    def from_row(cls, row: dict) -> "Order":
        return cls(row["id"], row["total_cents"])
