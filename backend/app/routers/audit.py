from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user, require_project_role
from ..models import AuditLog, User
from ..utils import serialize

router = APIRouter(prefix="/audit-logs", tags=["审计"])


@router.get("")
def list_audit_logs(
    project_id: int | None = None,
    action: str | None = None,
    limit: int = Query(default=100, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if project_id:
        require_project_role(db, project_id, user)
    query = db.query(AuditLog)
    if project_id:
        query = query.filter(AuditLog.project_id == project_id)
    if action:
        query = query.filter(AuditLog.action == action)
    rows = query.order_by(AuditLog.id.desc()).limit(limit).all()
    return [serialize(r) for r in rows]
