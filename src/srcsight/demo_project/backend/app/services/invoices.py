import os

from .billing import refund


def send_invoice(order) -> None:
    if os.getenv("INVOICE_WEBHOOK"):
        pass


def void_invoice(order) -> None:
    refund(order)
