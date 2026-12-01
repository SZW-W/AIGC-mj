from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session

from ..db import SessionLocal
from ..deps import user_from_token
from ..models import Project, ProjectMember
from ..services.events import manager

router = APIRouter()


def _can_access(db: Session, project_id: int, user) -> bool:
    project = db.get(Project, project_id)
    if not project:
        return False
    if project.owner_id == user.id or user.role == "admin":
        return True
    return (
        db.query(ProjectMember)
        .filter(ProjectMember.project_id == project_id, ProjectMember.user_id == user.id)
        .first()
        is not None
    )


@router.websocket("/ws/projects/{project_id}")
async def project_ws(websocket: WebSocket, project_id: int, token: str = ""):
    db: Session = SessionLocal()
    try:
        user = user_from_token(token, db)
        allowed = bool(user) and _can_access(db, project_id, user)
    finally:
        db.close()
    if not allowed:
        await websocket.close(code=4403)
        return
    await manager.connect(project_id, websocket)
    try:
        await websocket.send_json({"event": "connected", "data": {"project_id": project_id}})
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(project_id, websocket)
    except Exception:  # noqa: BLE001
        manager.disconnect(project_id, websocket)
