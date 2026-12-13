from fastapi import APIRouter, Depends

from ..db import get_session
from ..models import Order
from ..services.billing import charge
from ..services.shipping import quote

router = APIRouter(prefix="/api/orders")


@router.get("")
def list_orders(session=Depends(get_session)):
    return session.query(Order).all()


@router.post("")
def create_order(total_cents: int, session=Depends(get_session)):
    order = Order(total_cents=total_cents + quote(total_cents))
    charge(order)
    session.add(order)
    return order


@router.get("/export")
def export_orders(session=Depends(get_session)):
    return "id,total\n" + "\n".join(f"{o.id},{o.total_cents}" for o in session.query(Order))
