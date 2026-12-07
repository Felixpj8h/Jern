"""Health check, the signed-in session, logout, and account settings."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from .. import auth
from ..database import dialect_insert, get_db
from ..domain.account import account_settings
from ..models import AccountSettings
from ..schemas import AccountSettingsPayload, AccountSettingsUpdate
from .dependencies import ActorContext, get_actor_context

router = APIRouter()


@router.get("/api/v1/health")
def health(): return {"status": "ok"}


@router.get("/api/v1/session")
def session(request: Request):
    return {
        "email": getattr(request.state, "user_email", None),
        "name": getattr(request.state, "user_name", ""),
        "given_name": getattr(request.state, "user_given_name", ""),
        "picture": getattr(request.state, "user_picture", ""),
    }


@router.get("/api/v1/settings", response_model=AccountSettingsPayload)
def get_account_settings(actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    return account_settings(db, actor.owner_email)


@router.put("/api/v1/settings", response_model=AccountSettingsPayload)
def save_account_settings(payload: AccountSettingsUpdate, actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    changes = payload.model_dump(exclude_unset=True)
    saved = account_settings(db, actor.owner_email).model_copy(update=changes)
    values = saved.model_dump()
    insert = dialect_insert(db)
    statement = insert(AccountSettings).values(owner_email=actor.owner_email, **values)
    db.execute(statement.on_conflict_do_update(
        index_elements=[AccountSettings.owner_email],
        set_={name: getattr(statement.excluded, name) for name in changes} or {"ai_output_length": statement.excluded.ai_output_length},
    ))
    db.commit()
    return account_settings(db, actor.owner_email)


@router.post("/api/v1/session/logout")
def logout(request: Request):
    if not auth.is_trusted_origin(request.headers.get("origin", "")):
        raise HTTPException(403, "Invalid request origin.")
    auth._revoke_session(request.cookies.get(auth.SESSION_COOKIE, ""))
    response = JSONResponse({"saved": True})
    response.delete_cookie(auth.SESSION_COOKIE, path="/api/v1")
    return response
