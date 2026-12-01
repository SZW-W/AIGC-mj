"""解析服务：从结构化剧本抽取人物/场景/道具/服装/音色实体草稿。"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import EntityDraft, Script


def _upsert_draft(
    db: Session,
    project_id: int,
    script_id: int,
    entity_type: str,
    name: str,
    description: str = "",
    aliases: list | None = None,
    confidence: float = 0.9,
) -> EntityDraft:
    name = (name or "").strip()
    if not name:
        raise ValueError("empty")
    existing = (
        db.query(EntityDraft)
        .filter(
            EntityDraft.project_id == project_id,
            EntityDraft.entity_type == entity_type,
            EntityDraft.name == name,
        )
        .first()
    )
    if existing:
        existing.confidence = max(float(existing.confidence or 0), confidence)
        if description and not existing.description:
            existing.description = description
        if aliases:
            merged = list(dict.fromkeys((existing.aliases or []) + aliases))
            existing.aliases = merged
        return existing
    draft = EntityDraft(
        project_id=project_id,
        script_id=script_id,
        entity_type=entity_type,
        name=name[:200],
        aliases=aliases or [],
        description=description,
        source_scene_ids=[],
        confidence=confidence,
        status="pending",
    )
    db.add(draft)
    return draft


def parse_script(db: Session, script: Script) -> list[EntityDraft]:
    data = script.content_json or {}
    drafts: list[EntityDraft] = []

    for ent in data.get("entities") or []:
        etype = ent.get("type")
        if etype not in ("character", "scene", "prop", "costume", "voice"):
            continue
        drafts.append(
            _upsert_draft(
                db,
                script.project_id,
                script.id,
                etype,
                ent.get("name", ""),
                ent.get("description", ""),
                ent.get("aliases") or [],
                float(ent.get("confidence", 0.9)),
            )
        )

    for ep in data.get("episodes") or []:
        for sc in ep.get("scenes") or []:
            for name in sc.get("characters") or []:
                drafts.append(
                    _upsert_draft(db, script.project_id, script.id, "character", name, "", [], 0.92)
                )
            for name in sc.get("props") or []:
                drafts.append(_upsert_draft(db, script.project_id, script.id, "prop", name, "", [], 0.82))
            for name in sc.get("costumes") or []:
                drafts.append(
                    _upsert_draft(db, script.project_id, script.id, "costume", name, "", [], 0.8)
                )
            if sc.get("location"):
                drafts.append(
                    _upsert_draft(
                        db, script.project_id, script.id, "scene", sc["location"],
                        sc.get("description", ""), [], 0.9,
                    )
                )

    db.commit()
    unique: dict[tuple, EntityDraft] = {}
    for d in drafts:
        unique[(d.entity_type, d.name)] = d
    return list(unique.values())
