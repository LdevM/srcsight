"""Monthly reports from the 2019 dashboard. Nothing imports this anymore."""

from .db import SessionLocal
from .models import Order


def monthly_total() -> int:
    with SessionLocal() as s:
        return sum(o.total_cents for o in s.query(Order))
