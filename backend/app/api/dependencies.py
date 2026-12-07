"""Dependencies that routes declare with Depends(): the signed-in account and the user's local date."""
from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import Header, HTTPException, Request, status
from pydantic import BaseModel


class ActorContext(BaseModel):
    owner_email: str


def get_actor_context(request: Request) -> ActorContext:
    email = getattr(request.state, "user_email", None)
    if not email:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication context is missing.")
    return ActorContext(owner_email=email)


def request_today(local_date: Optional[date] = Header(None, alias="X-Jern-Today")) -> date:
    return local_date or date.today()
