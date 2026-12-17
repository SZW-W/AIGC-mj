"""解析服务：从结构化剧本抽取人物/场景/道具/服装/音色实体草稿。"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import EntityDraft, Episode, Scene, Script


def _upsert_draft(
    db: Session,
    project_id: int,
    script_id: int,
    entity_type: str,
    name: str,
    description: str = "",
    aliases: list | None = None,
    confidence: float = 0.9,
    source_scene_ids: list[int] | None = None,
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
        if source_scene_ids:
            existing.source_scene_ids = list(dict.fromkeys((existing.source_scene_ids or []) + source_scene_ids))
        return existing
    draft = EntityDraft(
        project_id=project_id,
        script_id=script_id,
        entity_type=entity_type,
        name=name[:200],
        aliases=aliases or [],
        description=description,
        source_scene_ids=list(dict.fromkeys(source_scene_ids or [])),
        confidence=confidence,
        status="pending",
    )
    db.add(draft)
    return draft


def parse_script(db: Session, script: Script) -> list[EntityDraft]:
    data = script.content_json or {}
    drafts: list[EntityDraft] = []
    # content_json scenes are plain dictionaries and intentionally do not carry
    # database IDs. Resolve their (episode_no, scene_no) keys to persisted rows.
    scene_ids = {
        (int(episode_no), int(scene_no)): int(scene_id)
        for scene_id, episode_no, scene_no in (
            db.query(Scene.id, Episode.episode_no, Scene.scene_no)
            .join(Episode, Episode.id == Scene.episode_id)
            .filter(Episode.script_id == script.id)
            .all()
        )
    }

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
                [int(scene_id) for scene_id in ent.get("source_scene_ids", []) if str(scene_id).isdigit()],
            )
        )

    for ep_index, ep in enumerate(data.get("episodes") or [], start=1):
        episode_no = int(ep.get("episode_no") or ep_index)
        for scene_index, sc in enumerate(ep.get("scenes") or [], start=1):
            if not isinstance(sc, dict):
                continue
            scene_no = int(sc.get("scene_no") or scene_index)
            source_scene_id = scene_ids.get((episode_no, scene_no))
            if source_scene_id is None:
                raw_id = sc.get("id")
                source_scene_id = int(raw_id) if str(raw_id or "").isdigit() else None
            source_scene_ids = [source_scene_id] if source_scene_id is not None else []
            for name in sc.get("characters") or []:
                drafts.append(
                    _upsert_draft(db, script.project_id, script.id, "character", name, "", [], 0.92, source_scene_ids)
                )
            for name in sc.get("props") or []:
                drafts.append(_upsert_draft(db, script.project_id, script.id, "prop", name, "", [], 0.82, source_scene_ids))
            for name in sc.get("costumes") or []:
                drafts.append(
                    _upsert_draft(db, script.project_id, script.id, "costume", name, "", [], 0.8, source_scene_ids)
                )
            if sc.get("location"):
                drafts.append(
                    _upsert_draft(
                        db, script.project_id, script.id, "scene", sc["location"],
                        sc.get("description", ""), [], 0.9, source_scene_ids,
                    )
                )

    db.commit()
    unique: dict[tuple, EntityDraft] = {}
    for d in drafts:
        unique[(d.entity_type, d.name)] = d
    return list(unique.values())
