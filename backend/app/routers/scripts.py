import io
import re
import zipfile
from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import SessionLocal, get_db
from ..deps import get_current_user, require_project_role
from ..models import Asset, EntityDraft, Episode, Project, Scene, Script, ScriptRevision, User
from ..services import asset_service, parser_service, script_service
from ..utils import serialize

router = APIRouter(tags=["剧本与解析"])


class GenerateIn(BaseModel):
    project_id: int
    inspiration: str = ""
    novel_text: str = ""
    params: dict = {}


class ScriptPatch(BaseModel):
    title: str | None = None
    status: str | None = None
    content_json: dict | None = None


class MergeIn(BaseModel):
    merged_into: int | None = None


def _validate_upload_filename(filename: str) -> str:
    safe_name = (filename or "").strip()
    if not safe_name.lower().endswith((".txt", ".md", ".docx")):
        raise HTTPException(
            status_code=415,
            detail={"code": "ERR_FILE_TYPE", "message": "仅支持 TXT、MD、DOCX 文件"},
        )
    return safe_name


def _extract_upload(filename: str, content: bytes) -> str:
    name = (filename or "").lower()
    if name.endswith(".docx"):
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                xml = zf.read("word/document.xml").decode("utf-8", "ignore")
            xml = re.sub(r"</w:p>", "\n", xml)
            return re.sub(r"<[^>]+>", "", xml)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(
                status_code=422, detail={"code": "ERR_VALIDATION_FAILED", "message": f"DOCX 解析失败：{exc}"}
            ) from exc
    return content.decode("utf-8", "ignore")


def _script_detail(db: Session, script: Script) -> dict:
    data = serialize(script)
    episodes = (
        db.query(Episode).filter(Episode.script_id == script.id).order_by(Episode.episode_no.asc()).all()
    )
    ep_list = []
    for ep in episodes:
        scenes = (
            db.query(Scene).filter(Scene.episode_id == ep.id).order_by(Scene.scene_no.asc()).all()
        )
        ep_item = serialize(ep)
        ep_item["scenes"] = [serialize(s) for s in scenes]
        ep_list.append(ep_item)
    data["episodes"] = ep_list
    return data


@router.post("/scripts/upload")
async def upload_novel(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
):
    filename = _validate_upload_filename(file.filename or "")
    content = await file.read()
    if len(content) > 20 * 1024 * 1024:
        raise HTTPException(
            status_code=413, detail={"code": "ERR_FILE_TOO_LARGE", "message": "单文件不能超过 20MB，请分卷上传"}
        )
    text = _extract_upload(filename, content)
    if len(text) > 1_000_000:
        raise HTTPException(
            status_code=422, detail={"code": "ERR_VALIDATION_FAILED", "message": "文本超过 100 万字，请分卷处理"}
        )
    return {
        "filename": filename,
        "chars": len(text),
        "text": text,
        "need_split": len(text) > 50000,
    }


@router.post("/scripts/generate")
async def generate_script(
    payload: GenerateIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_project_role(db, payload.project_id, user, ("owner", "editor"))
    project = db.get(Project, payload.project_id)
    if not project:
        raise HTTPException(status_code=404, detail={"code": "ERR_PROJECT_NOT_FOUND", "message": "项目不存在"})
    if not payload.inspiration.strip() and not payload.novel_text.strip():
        raise HTTPException(
            status_code=422, detail={"code": "ERR_VALIDATION_FAILED", "message": "请填写灵感或上传小说"}
        )
    params = dict(payload.params or {})
    params.setdefault("episode_count", project.episode_count)
    params.setdefault("aspect_ratio", project.aspect_ratio)
    params.setdefault("style", (project.style_profile or {}).get("style", "国风漫剧"))
    params.setdefault("style_profile", project.style_profile or {})
    project_id = project.id
    user_id = user.id
    inspiration = payload.inspiration
    novel_text = payload.novel_text

    async def event_gen():
        session = SessionLocal()
        try:
            proj = session.get(Project, project_id)
            async for chunk in script_service.stream_generate(
                session, proj, user_id, inspiration, novel_text, params
            ):
                yield chunk
        except Exception as exc:  # noqa: BLE001
            import json

            yield f"event: error\ndata: {json.dumps({'message': str(exc)}, ensure_ascii=False)}\n\n"
        finally:
            session.close()

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


@router.get("/projects/{project_id}/scripts")
def list_scripts(
    project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    require_project_role(db, project_id, user)
    rows = (
        db.query(Script).filter(Script.project_id == project_id).order_by(Script.updated_at.desc()).all()
    )
    return [serialize(s) for s in rows]


@router.get("/scripts/{script_id}")
def get_script(script_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    script = db.get(Script, script_id)
    if not script:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "剧本不存在"})
    require_project_role(db, script.project_id, user)
    return _script_detail(db, script)


@router.get("/scripts/{script_id}/versions")
def list_script_versions(
    script_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    script = db.get(Script, script_id)
    if not script:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "剧本不存在"})
    require_project_role(db, script.project_id, user)
    rows = (
        db.query(ScriptRevision)
        .filter(ScriptRevision.script_id == script_id)
        .order_by(ScriptRevision.version.desc())
        .all()
    )
    return [serialize(row) for row in rows]


@router.patch("/scripts/{script_id}")
def patch_script(
    script_id: int, payload: ScriptPatch, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    script = db.get(Script, script_id)
    if not script:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "剧本不存在"})
    require_project_role(db, script.project_id, user, ("owner", "editor"))
    if payload.title is not None or payload.content_json is not None:
        previous = (
            db.query(ScriptRevision)
            .filter(ScriptRevision.script_id == script.id, ScriptRevision.version == script.version)
            .first()
        )
        if not previous:
            db.add(
                ScriptRevision(
                    script_id=script.id,
                    version=script.version,
                    title=script.title,
                    content_json=script.content_json or {},
                    created_by=user.id,
                )
            )
    if payload.title is not None:
        script.title = payload.title
    if payload.status:
        script.status = payload.status
    script.version = (script.version or 1) + 1
    if payload.content_json is not None:
        script_service.persist_script(db, script, payload.content_json)
    db.commit()
    db.refresh(script)
    return _script_detail(db, script)


@router.post("/scripts/{script_id}/parse")
def parse_script(script_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    script = db.get(Script, script_id)
    if not script:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "剧本不存在"})
    require_project_role(db, script.project_id, user, ("owner", "editor"))
    drafts = parser_service.parse_script(db, script)
    return {
        "items": [serialize(d) for d in drafts],
        "total": len(drafts),
        "low_confidence": len([d for d in drafts if float(d.confidence or 0) < 0.85]),
    }


@router.get("/entity-drafts")
def list_entity_drafts(
    project_id: int,
    status: str = Query(default="pending"),
    entity_type: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_project_role(db, project_id, user)
    query = db.query(EntityDraft).filter(EntityDraft.project_id == project_id)
    if status != "all":
        query = query.filter(EntityDraft.status == status)
    if entity_type:
        query = query.filter(EntityDraft.entity_type == entity_type)
    rows = query.order_by(EntityDraft.confidence.asc(), EntityDraft.id.asc()).all()
    return [serialize(d) for d in rows]


@router.post("/entity-drafts/{draft_id}/confirm")
def confirm_entity(
    draft_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    draft = db.get(EntityDraft, draft_id)
    if not draft:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "实体草稿不存在"})
    require_project_role(db, draft.project_id, user, ("owner", "editor"))
    project = db.get(Project, draft.project_id)
    asset = (
        db.query(Asset)
        .filter(
            Asset.project_id == draft.project_id,
            Asset.type == draft.entity_type,
            Asset.name == draft.name,
        )
        .first()
    )
    if not asset:
        asset = asset_service.create_asset(
            db,
            draft.project_id,
            draft.entity_type,
            draft.name,
            user.id,
            metadata={"description": draft.description, "aliases": draft.aliases},
            change_note="由剧本解析确认生成",
            style_profile=project.style_profile if project else None,
        )
    draft.status = "confirmed"
    draft.asset_id = asset.id
    db.commit()
    db.refresh(draft)
    return {"draft": serialize(draft), "asset": serialize(asset)}


@router.post("/entity-drafts/confirm-batch")
def confirm_entities_batch(
    project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    require_project_role(db, project_id, user, ("owner", "editor"))
    project = db.get(Project, project_id)
    drafts = (
        db.query(EntityDraft)
        .filter(EntityDraft.project_id == project_id, EntityDraft.status == "pending")
        .all()
    )
    created = 0
    for draft in drafts:
        asset = (
            db.query(Asset)
            .filter(
                Asset.project_id == project_id,
                Asset.type == draft.entity_type,
                Asset.name == draft.name,
            )
            .first()
        )
        if not asset:
            asset = asset_service.create_asset(
                db, project_id, draft.entity_type, draft.name, user.id,
                metadata={"description": draft.description, "aliases": draft.aliases},
                change_note="批量确认生成",
                style_profile=project.style_profile if project else None,
            )
            created += 1
        draft.status = "confirmed"
        draft.asset_id = asset.id
    db.commit()
    return {"confirmed": len(drafts), "created_assets": created}


@router.post("/entity-drafts/{draft_id}/discard")
def discard_entity(draft_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    draft = db.get(EntityDraft, draft_id)
    if not draft:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "实体草稿不存在"})
    require_project_role(db, draft.project_id, user, ("owner", "editor"))
    draft.status = "discarded"
    db.commit()
    return serialize(draft)


@router.patch("/entity-drafts/{draft_id}")
def update_entity(
    draft_id: int,
    payload: dict,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    draft = db.get(EntityDraft, draft_id)
    if not draft:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "实体草稿不存在"})
    require_project_role(db, draft.project_id, user, ("owner", "editor"))
    for field in ("name", "description", "aliases", "confidence"):
        if field in payload and payload[field] is not None:
            setattr(draft, field, payload[field])
    db.commit()
    return serialize(draft)


@router.post("/entity-drafts/{draft_id}/merge")
def merge_entity(
    draft_id: int, payload: MergeIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    draft = db.get(EntityDraft, draft_id)
    if not draft:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "实体草稿不存在"})
    require_project_role(db, draft.project_id, user, ("owner", "editor"))
    draft.status = "merged"
    draft.merged_into = payload.merged_into
    db.commit()
    return serialize(draft)
