"""Account settings that several routes read."""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import AIOutputLength, AccountSettings
from ..schemas import AccountSettingsPayload


def account_output_length(db: Session, owner_email: str) -> AIOutputLength:
    settings = db.get(AccountSettings, owner_email)
    return settings.ai_output_length if settings else "normal"


def account_settings(db: Session, owner_email: str) -> AccountSettingsPayload:
    settings = db.get(AccountSettings, owner_email)
    if not settings:
        return AccountSettingsPayload()
    return AccountSettingsPayload(ai_output_length=settings.ai_output_length, weight_goal=settings.weight_goal, target_weight=settings.target_weight)
