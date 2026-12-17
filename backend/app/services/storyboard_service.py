"""分镜服务：按集拆镜、资产绑定、提示词模板注入、线稿预演标记。"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import Asset, Episode, Project, Scene, Shot, ShotAssetBinding, Storyboard

SHOT_SIZES = ["特写", "近景", "中景", "全景", "远景"]
CAMERA_MOVES = ["固定", "推镜", "拉镜", "跟拍", "摇镜"]


class ShotValidationError(Exception):
    pass


def _scene_shot_count(scene: Scene) -> int:
    dialogues = scene.dialogues or []
    return max(3, min(6, len(dialogues) + 2))


def _compose_prompt(db: Session, project: Project, shot: Shot, bindings: list[ShotAssetBinding]) -> str:
    profile = project.style_profile or {}
    style = profile.get("style") or "国风漫剧"
    storyboard_style = profile.get("storyboard_style") or style
    parts = [f"整体视觉风格：{style}", f"分镜画面风格：{storyboard_style}", shot.shot_size, shot.camera_move, shot.action]
    for b in bindings:
        asset = db.get(Asset, b.asset_id)
        if asset and asset.canonical_prompt:
            parts.append(f"[{asset.name}] {asset.canonical_prompt}")
            category_key = {
                "character": "character_style", "costume": "costume_style",
                "scene": "scene_style", "prop": "prop_style",
            }.get(asset.type)
            if category_key and profile.get(category_key):
                parts.append(f"{asset.name}分类风格：{profile[category_key]}")
    if profile.get("negative_prompt"):
        parts.append(f"避免：{profile['negative_prompt']}")
    return "，".join(p for p in parts if p)


def rebuild_shot_prompt(db: Session, project: Project, shot: Shot) -> str:
    bindings = db.query(ShotAssetBinding).filter(ShotAssetBinding.shot_id == shot.id).all()
    shot.prompt = _compose_prompt(db, project, shot, bindings)
    return shot.prompt


def generate_storyboard_for_episode(
    db: Session,
    project: Project,
    episode: Episode,
    user_id: int,
    params: dict | None = None,
) -> tuple[Storyboard, list[Shot]]:
    params = params or {}
    scenes = (
        db.query(Scene)
        .filter(Scene.episode_id == episode.id)
        .order_by(Scene.scene_no.asc())
        .all()
    )
    if not scenes:
        raise ShotValidationError("该集暂无分场剧本，请先生成或编辑剧本")

    counts = {s.id: _scene_shot_count(s) for s in scenes}
    total = sum(counts.values())
    idx = 0
    while total < 20:  # 保证单集 20-60 镜头
        scene = scenes[idx % len(scenes)]
        counts[scene.id] += 1
        total += 1
        idx += 1
    while total > 60:
        scene = scenes[idx % len(scenes)]
        if counts[scene.id] > 3:
            counts[scene.id] -= 1
            total -= 1
        idx += 1

    version = (
        db.query(Storyboard).filter(Storyboard.episode_id == episode.id).count() + 1
    )
    storyboard = Storyboard(
        project_id=project.id,
        episode_id=episode.id,
        version=version,
        status="draft",
        created_by=user_id,
    )
    db.add(storyboard)
    db.flush()

    style_name = (project.style_profile or {}).get("style") or "国风漫剧"
    shots: list[Shot] = []
    shot_no = 1
    for scene in scenes:
        asset_by_name = {
            (a.type, a.name): a
            for a in db.query(Asset)
            .filter(Asset.project_id == project.id, Asset.status == "active")
            .all()
        }
        voice_assets = [a for (t, _), a in asset_by_name.items() if t == "voice"]
        dialogue_list = scene.dialogues or []
        for i in range(counts[scene.id]):
            dialogue_item = dialogue_list[i % len(dialogue_list)] if dialogue_list else {}
            dialogue_text = ""
            if isinstance(dialogue_item, dict):
                role = dialogue_item.get("role", "")
                line = dialogue_item.get("line", "")
                dialogue_text = f"{role}：{line}" if line else ""
            elif isinstance(dialogue_item, str):
                dialogue_text = dialogue_item
            action = scene.description or "角色表演推进剧情"
            if i == 0:
                action = f"开场空镜，交代{scene.location}环境。" + action[:60]
            elif dialogue_text:
                action = f"{dialogue_text} 角色情绪饱满，镜头强调表情与动作。"
            shot = Shot(
                storyboard_id=storyboard.id,
                project_id=project.id,
                episode_id=episode.id,
                scene_id=scene.id,
                shot_no=shot_no,
                duration_sec=3 + (i % 4),
                shot_size=SHOT_SIZES[(shot_no - 1) % len(SHOT_SIZES)],
                camera_move=CAMERA_MOVES[(shot_no - 1) % len(CAMERA_MOVES)],
                action=action[:500],
                dialogue=dialogue_text,
                dirty=False,
                status="draft",
                source_ref=f"ep{episode.episode_no}-sc{scene.scene_no}",
            )
            db.add(shot)
            db.flush()

            bindings: list[ShotAssetBinding] = []

            def bind(asset: Asset | None, role: str) -> None:
                if not asset:
                    return
                binding = ShotAssetBinding(
                    shot_id=shot.id,
                    asset_id=asset.id,
                    asset_version_id=asset.current_version_id,
                    role=role,
                    locked=False,
                )
                db.add(binding)
                bindings.append(binding)

            scene_asset = asset_by_name.get(("scene", scene.location))
            bind(scene_asset, "scene")
            for ci, name in enumerate(scene.characters or []):
                bind(asset_by_name.get(("character", name)), "lead" if ci == 0 else "support")
            for name in scene.props or []:
                bind(asset_by_name.get(("prop", name)), "prop")
            for name in scene.costumes or []:
                bind(asset_by_name.get(("costume", name)), "costume")
            if dialogue_list:
                voice = None
                for character_name in scene.characters or []:
                    voice = asset_by_name.get(("voice", character_name)) or voice
                if voice is None and voice_assets:
                    voice = voice_assets[0]
                bind(voice, "voice")

            db.flush()
            shot.status = "ready" if bindings else "draft"
            shot.prompt = _compose_prompt(db, project, shot, bindings) or style_name
            shots.append(shot)
            shot_no += 1

    db.commit()
    return storyboard, shots


def unbound_shots(db: Session, shot_ids: list[int]) -> list[int]:
    if not shot_ids:
        return []
    bound = {
        row[0]
        for row in db.query(ShotAssetBinding.shot_id)
        .filter(ShotAssetBinding.shot_id.in_(shot_ids))
        .all()
    }
    return [sid for sid in shot_ids if sid not in bound]
