"""Dashboard routes: weekly training totals, the muscle heat map, and one exercise's muscle map."""
from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..database import get_db
from ..domain.analytics import exercise_body_map, training_body_map, training_dashboard
from .dependencies import request_today

router = APIRouter()


@router.get("/api/v1/dashboard")
def dashboard(selected_week: Optional[date] = None, comparison: Literal['previous', 'average', 'custom'] = 'previous', compare_week: Optional[date] = None, through_today: bool = False, db: Session = Depends(get_db), today: date = Depends(request_today)):
    return training_dashboard(db, include_bodyweight=True, selected_week=selected_week, comparison=comparison, compare_week=compare_week, through_today=through_today, local_today=today)


@router.get("/api/v1/dashboard/body-map")
def dashboard_body_map(selected_week: Optional[date] = None, through_today: bool = False, period: Literal['auto', 'week', 'last_seven_days'] = 'auto', db: Session = Depends(get_db), today: date = Depends(request_today)):
    return training_body_map(db, allow_remote=True, selected_week=selected_week, through_today=through_today, period=period, local_today=today)


@router.get("/api/v1/dashboard/exercise-body-map")
def dashboard_exercise_body_map(name: str = Query("", max_length=180), primary: Optional[str] = Query(None, max_length=200), secondary: list[str] = Query([], max_length=12), group: Optional[str] = Query(None, max_length=40)):
    """The muscles one exercise trains, from the muscle labels saved with its latest session."""
    return exercise_body_map(name=name, primary=primary, secondary=secondary, group=group, allow_remote=True)
