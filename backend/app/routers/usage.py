from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user, require_project_role
from ..models import UsageLog, User
from ..utils import serialize

router = APIRouter(prefix="/usage", tags=["用量与成本"])


def _aggregate(db: Session, project_id: int | None, dimension: str, days: int):
    since = datetime.now() - timedelta(days=days)
    query = db.query(UsageLog).filter(UsageLog.created_at >= since)
    if project_id:
        query = query.filter(UsageLog.project_id == project_id)
    rows = query.all()
    buckets: dict[str, dict] = {}
    for row in rows:
        if dimension == "provider":
            key = f"{row.provider_id or 0}-{row.model_name}"
        elif dimension == "model":
            key = row.model_name or "unknown"
        elif dimension == "user":
            key = str(row.user_id or 0)
        else:
            key = (row.created_at or datetime.now()).strftime("%Y-%m-%d")
        bucket = buckets.setdefault(
            key, {"key": key, "token_in": 0, "token_out": 0, "generated_sec": 0.0, "cost": 0.0, "calls": 0}
        )
        bucket["token_in"] += row.token_in or 0
        bucket["token_out"] += row.token_out or 0
        bucket["generated_sec"] += float(row.generated_sec or 0)
        bucket["cost"] += float(row.estimated_cost or 0)
        bucket["calls"] += 1
    items = sorted(buckets.values(), key=lambda x: x["key"])
    for item in items:
        item["cost"] = round(item["cost"], 4)
        item["generated_sec"] = round(item["generated_sec"], 2)
    return {
        "items": items,
        "totals": {
            "token_in": sum(i["token_in"] for i in items),
            "token_out": sum(i["token_out"] for i in items),
            "generated_sec": round(sum(i["generated_sec"] for i in items), 2),
            "cost": round(sum(i["cost"] for i in items), 4),
            "calls": sum(i["calls"] for i in items),
            "currency": "CNY",
        },
    }


@router.get("")
def usage_summary(
    project_id: int | None = None,
    group_by: str = Query(default="day"),
    days: int = 30,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if project_id:
        require_project_role(db, project_id, user)
    if group_by not in ("day", "provider", "model", "user"):
        group_by = "day"
    return _aggregate(db, project_id, group_by, days)


@router.get("/logs")
def usage_logs(
    project_id: int | None = None,
    page: int = 1,
    page_size: int = 100,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if project_id:
        require_project_role(db, project_id, user)
    query = db.query(UsageLog)
    if project_id:
        query = query.filter(UsageLog.project_id == project_id)
    total = query.count()
    rows = (
        query.order_by(UsageLog.id.desc())
        .offset(max(0, (page - 1) * page_size))
        .limit(page_size)
        .all()
    )
    return {"items": [serialize(r) for r in rows], "total": total}
