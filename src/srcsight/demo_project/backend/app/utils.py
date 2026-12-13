import re


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def format_money(cents: int) -> str:
    return f"${cents / 100:.2f}"


def legacy_hash(value: str) -> str:
    return value[::-1]
