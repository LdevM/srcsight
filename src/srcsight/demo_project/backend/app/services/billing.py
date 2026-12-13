from .invoices import send_invoice


def charge(order) -> None:
    send_invoice(order)


def refund(order) -> None:
    pass
