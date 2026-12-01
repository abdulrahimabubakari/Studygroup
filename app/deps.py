from fastapi import Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Member
from app.security import hash_token


def get_current_member(
    authorization: str | None = Header(default=None), db: Session = Depends(get_db)
) -> Member:
    unauthorized = HTTPException(
        status_code=401, detail="Missing or invalid token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if not authorization or not authorization.lower().startswith("bearer "):
        raise unauthorized
    token = authorization[7:].strip()
    member = db.scalar(select(Member).where(Member.token_hash == hash_token(token)))
    if member is None:
        raise unauthorized
    return member


def require_creator(member: Member = Depends(get_current_member)) -> Member:
    if not member.is_creator:
        raise HTTPException(status_code=403, detail="Only the room creator can do that")
    return member
