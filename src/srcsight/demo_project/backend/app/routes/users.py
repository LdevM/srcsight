from fastapi import APIRouter, Depends

from ..db import get_session
from ..models import User
from ..utils import slugify

router = APIRouter(prefix="/api/users")


@router.get("")
def list_users(session=Depends(get_session)):
    return [{"id": u.id, "slug": slugify(u.name)} for u in session.query(User)]


@router.get("/{user_id}")
def get_user(user_id: int, session=Depends(get_session)):
    return session.get(User, user_id)


@router.delete("/{user_id}")
def delete_user(user_id: int, session=Depends(get_session)):
    session.delete(session.get(User, user_id))
