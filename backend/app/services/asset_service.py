"""资产服务：资产 CRUD、版本链、快照。"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import Asset, AssetVersion

TYPE_LABELS = {
    "character": "人物",
    "scene": "场景",
    "prop": "道具",
    "costume": "服装",
    "voice": "音色",
    "style": "风格",
    "reference": "参考图",
    "bgm": "背景音乐",
}


STYLE_KEYS = {
    "character": "character_style",
    "costume": "costume_style",
    "scene": "scene_style",
    "prop": "prop_style",
    "style": "storyboard_style",
}


def style_for_asset(style_profile: dict | None, asset_type: str) -> str:
    profile = style_profile or {}
    return (profile.get(STYLE_KEYS.get(asset_type, "")) or profile.get("style") or "国风漫剧").strip()


def default_prompt(asset_type: str, name: str, style_profile: dict | None = None) -> str:
    label = TYPE_LABELS.get(asset_type, asset_type)
    style = style_for_asset(style_profile, asset_type)
    if asset_type == "character":
        return f"{name}，{label}设定，三视图，面部特征一致，{style}，高清细节"
    if asset_type == "scene":
        return f"{name}，{label}环境，{style}，电影感构图，柔和光影"
    if asset_type == "voice":
        return f"{name}，{label}，自然语气，情绪贴合角色"
    return f"{name}，{label}设计，{style}，高清细节"


def asset_snapshot(asset: Asset) -> dict:
    return {
        "id": asset.id,
        "type": asset.type,
        "name": asset.name,
        "canonical_prompt": asset.canonical_prompt,
        "negative_prompt": asset.negative_prompt,
        "reference_urls": asset.reference_urls,
        "metadata": asset.metadata_json,
        "source": asset.source,
        "version_no": asset.version_no,
    }


def create_asset(
    db: Session,
    project_id: int,
    asset_type: str,
    name: str,
    user_id: int,
    canonical_prompt: str = "",
    negative_prompt: str = "",
    reference_urls: list | None = None,
    metadata: dict | None = None,
    source: str = "original",
    change_note: str = "初始版本",
    style_profile: dict | None = None,
) -> Asset:
    asset = Asset(
        project_id=project_id,
        type=asset_type,
        name=name[:200],
        canonical_prompt=canonical_prompt or default_prompt(asset_type, name, style_profile),
        negative_prompt=negative_prompt,
        reference_urls=reference_urls or [],
        metadata_json=metadata or {},
        source=source,
        status="active",
        version_no=1,
    )
    db.add(asset)
    db.flush()
    version = AssetVersion(
        asset_id=asset.id,
        version_no=1,
        parent_id=None,
        change_note=change_note[:500],
        payload=asset_snapshot(asset),
        created_by=user_id,
    )
    db.add(version)
    db.flush()
    asset.current_version_id = version.id
    db.commit()
    db.refresh(asset)
    return asset


def update_asset(
    db: Session,
    asset: Asset,
    changes: dict,
    change_note: str,
    user_id: int,
) -> AssetVersion:
    for field in ("name", "canonical_prompt", "negative_prompt", "source", "status", "license_file_url"):
        if field in changes and changes[field] is not None:
            setattr(asset, field, changes[field])
    if "reference_urls" in changes and changes["reference_urls"] is not None:
        asset.reference_urls = changes["reference_urls"]
    if "metadata" in changes and changes["metadata"] is not None:
        asset.metadata_json = changes["metadata"]

    parent_id = asset.current_version_id
    asset.version_no = (asset.version_no or 1) + 1
    version = AssetVersion(
        asset_id=asset.id,
        version_no=asset.version_no,
        parent_id=parent_id,
        change_note=(change_note or "更新")[:500],
        payload=asset_snapshot(asset),
        created_by=user_id,
    )
    db.add(version)
    db.flush()
    asset.current_version_id = version.id
    db.commit()
    db.refresh(asset)
    db.refresh(version)
    return version
