from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DECIMAL,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )


class User(Base, TimestampMixin):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(191), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(String(100), default="")
    role: Mapped[str] = mapped_column(Enum("admin", "user", name="user_role"), default="user")
    status: Mapped[int] = mapped_column(Integer, default=1, index=True)
    __table_args__ = (Index("idx_status", "status"),)


class Project(Base, TimestampMixin):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    owner_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    mode: Mapped[str] = mapped_column(Enum("pipeline", "canvas", name="project_mode"), default="pipeline")
    aspect_ratio: Mapped[str] = mapped_column(String(20), default="9:16")
    episode_count: Mapped[int] = mapped_column(Integer, default=30)
    episode_duration_sec: Mapped[int] = mapped_column(Integer, default=90)
    style_profile: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(
        Enum("active", "archived", "deleted", name="project_status"), default="active"
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    thumbnail: Mapped[str | None] = mapped_column(String(500), nullable=True)
    __table_args__ = (
        Index("idx_owner_status", "owner_id", "status"),
        Index("idx_deleted_at", "deleted_at"),
    )


class ProjectMember(Base, TimestampMixin):
    __tablename__ = "project_members"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("projects.id"), nullable=False)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"), nullable=False)
    role: Mapped[str] = mapped_column(Enum("owner", "editor", "viewer", name="member_role"), default="editor")
    invited_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"), nullable=True)
    __table_args__ = (
        UniqueConstraint("project_id", "user_id", name="uq_member"),
        Index("idx_user", "user_id"),
    )


class Script(Base, TimestampMixin):
    __tablename__ = "scripts"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("projects.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), default="")
    source_type: Mapped[str] = mapped_column(
        Enum("inspiration", "novel", "outline", name="script_source"), default="inspiration"
    )
    source_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    content_json: Mapped[dict] = mapped_column(JSON, default=dict)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(
        Enum("draft", "confirmed", "archived", name="script_status"), default="draft"
    )
    created_by: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    __table_args__ = (Index("idx_project_status", "project_id", "status"),)


class ScriptRevision(Base, TimestampMixin):
    __tablename__ = "script_revisions"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    script_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("scripts.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(200), default="")
    content_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"), nullable=False)
    __table_args__ = (
        UniqueConstraint("script_id", "version", name="uq_script_revision"),
        Index("idx_script_revision", "script_id", "version"),
    )


class Episode(Base, TimestampMixin):
    __tablename__ = "episodes"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    script_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("scripts.id"), nullable=False)
    project_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("projects.id"), nullable=False)
    episode_no: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(200), default="")
    synopsis: Mapped[str] = mapped_column(Text, default="")
    __table_args__ = (
        UniqueConstraint("script_id", "episode_no", name="uq_script_episode"),
        Index("idx_project_episode", "project_id", "episode_no"),
    )


class Scene(Base, TimestampMixin):
    __tablename__ = "scenes"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    episode_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("episodes.id"), nullable=False)
    project_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("projects.id"), nullable=False)
    scene_no: Mapped[int] = mapped_column(Integer, nullable=False)
    location: Mapped[str] = mapped_column(String(200), default="")
    time_of_day: Mapped[str] = mapped_column(String(50), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    characters: Mapped[list] = mapped_column(JSON, default=list)
    props: Mapped[list] = mapped_column(JSON, default=list)
    costumes: Mapped[list] = mapped_column(JSON, default=list)
    dialogues: Mapped[list] = mapped_column(JSON, default=list)
    source_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    __table_args__ = (Index("idx_episode_no", "episode_id", "scene_no"),)


class EntityDraft(Base, TimestampMixin):
    __tablename__ = "entity_drafts"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("projects.id"), nullable=False)
    script_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("scripts.id"), nullable=False)
    entity_type: Mapped[str] = mapped_column(
        Enum("character", "scene", "prop", "costume", "voice", name="entity_type"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    aliases: Mapped[list] = mapped_column(JSON, default=list)
    description: Mapped[str] = mapped_column(Text, default="")
    source_scene_ids: Mapped[list] = mapped_column(JSON, default=list)
    confidence: Mapped[float] = mapped_column(DECIMAL(5, 4), default=0.9)
    status: Mapped[str] = mapped_column(
        Enum("pending", "confirmed", "merged", "discarded", name="entity_status"), default="pending"
    )
    merged_into: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    asset_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    __table_args__ = (
        Index("idx_project_status_type", "project_id", "status", "entity_type"),
        Index("idx_confidence", "confidence"),
    )


class Asset(Base, TimestampMixin):
    __tablename__ = "assets"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("projects.id"), nullable=False)
    type: Mapped[str] = mapped_column(
        Enum(
            "character", "scene", "prop", "costume", "voice", "style", "reference", "bgm",
            name="asset_type",
        ),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    canonical_prompt: Mapped[str] = mapped_column(Text, default="")
    negative_prompt: Mapped[str] = mapped_column(Text, default="")
    reference_urls: Mapped[list] = mapped_column(JSON, default=list)
    metadata_json: Mapped[dict] = mapped_column("metadata", JSON, default=dict)
    source: Mapped[str] = mapped_column(
        Enum("original", "licensed", "third_party", name="asset_source"), default="original"
    )
    license_file_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(Enum("active", "archived", name="asset_status"), default="active")
    current_version_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    version_no: Mapped[int] = mapped_column(Integer, default=1)
    __table_args__ = (
        Index("idx_project_type_status", "project_id", "type", "status"),
        Index("idx_name", "name"),
    )


class AssetVersion(Base, TimestampMixin):
    __tablename__ = "asset_versions"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    asset_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("assets.id"), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("asset_versions.id"), nullable=True)
    change_note: Mapped[str] = mapped_column(String(500), default="")
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    __table_args__ = (
        UniqueConstraint("asset_id", "version_no", name="uq_asset_version"),
        Index("idx_parent", "parent_id"),
    )


class ShotAssetBinding(Base, TimestampMixin):
    __tablename__ = "shot_asset_bindings"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    shot_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("shots.id"), nullable=False)
    asset_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("assets.id"), nullable=False)
    asset_version_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("asset_versions.id"), nullable=True
    )
    role: Mapped[str] = mapped_column(
        Enum("lead", "support", "prop", "scene", "costume", "voice", "style", name="binding_role"),
        default="support",
    )
    locked: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    __table_args__ = (
        UniqueConstraint("shot_id", "asset_id", "role", name="uq_shot_asset_role"),
        Index("idx_asset_version", "asset_version_id"),
    )


class Storyboard(Base, TimestampMixin):
    __tablename__ = "storyboards"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("projects.id"), nullable=False)
    episode_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("episodes.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(
        Enum("draft", "confirmed", "archived", name="storyboard_status"), default="draft"
    )
    created_by: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    __table_args__ = (Index("idx_episode", "episode_id", "version"),)


class Shot(Base, TimestampMixin):
    __tablename__ = "shots"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    storyboard_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("storyboards.id"), nullable=False)
    project_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("projects.id"), nullable=False)
    episode_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("episodes.id"), nullable=False)
    scene_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("scenes.id"), nullable=False)
    shot_no: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_sec: Mapped[float] = mapped_column(DECIMAL(6, 2), default=5)
    shot_size: Mapped[str] = mapped_column(String(50), default="中景")
    camera_move: Mapped[str] = mapped_column(String(100), default="固定")
    action: Mapped[str] = mapped_column(Text, default="")
    dialogue: Mapped[str] = mapped_column(Text, default="")
    prompt: Mapped[str] = mapped_column(Text, default="")
    prompt_template_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("prompt_templates.id"), nullable=True
    )
    dirty: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    status: Mapped[str] = mapped_column(
        Enum("draft", "ready", "generating", "done", "failed", name="shot_status"), default="draft"
    )
    source_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    __table_args__ = (
        UniqueConstraint("storyboard_id", "shot_no", name="uq_storyboard_shot"),
        Index("idx_project_status", "project_id", "status"),
        Index("idx_scene", "scene_id"),
    )


class PromptTemplate(Base, TimestampMixin):
    __tablename__ = "prompt_templates"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    project_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("projects.id"), nullable=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    type: Mapped[str] = mapped_column(
        Enum("text", "image", "video", "tts", name="template_type"), default="image"
    )
    content: Mapped[str] = mapped_column(Text, default="")
    variables: Mapped[list] = mapped_column(JSON, default=list)
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"), nullable=True)
    __table_args__ = (Index("idx_project_type", "project_id", "type"),)


class GenerationJob(Base, TimestampMixin):
    __tablename__ = "generation_jobs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("projects.id"), nullable=False)
    shot_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("shots.id"), nullable=False)
    asset_version_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    model_provider_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("model_providers.id"), nullable=True
    )
    model_name: Mapped[str] = mapped_column(String(100), default="")
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(
        Enum(
            "QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "RETRYING", "ARCHIVED", "CANCELLED",
            name="job_status",
        ),
        default="QUEUED",
    )
    progress: Mapped[int] = mapped_column(Integer, default=0)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    worker_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    logs: Mapped[list] = mapped_column(JSON, default=list)
    input_refs: Mapped[list] = mapped_column(JSON, default=list)
    output_refs: Mapped[list] = mapped_column(JSON, default=list)
    sync_batch_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("sync_batches.id"), nullable=True
    )
    __table_args__ = (
        Index("idx_project_status", "project_id", "status"),
        Index("idx_shot", "shot_id"),
        Index("idx_sync_batch", "sync_batch_id"),
    )


class Clip(Base, TimestampMixin):
    __tablename__ = "clips"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("projects.id"), nullable=False)
    job_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("generation_jobs.id"), nullable=False)
    shot_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("shots.id"), nullable=False)
    media_url: Mapped[str] = mapped_column(String(500), default="")
    media_type: Mapped[str] = mapped_column(String(20), default="image")
    duration_sec: Mapped[float] = mapped_column(DECIMAL(6, 2), default=5)
    resolution: Mapped[str] = mapped_column(String(20), default="1080x1920")
    version: Mapped[int] = mapped_column(Integer, default=1)
    review_status: Mapped[str] = mapped_column(
        Enum("pending", "accepted", "rejected", name="clip_review"), default="pending"
    )
    reject_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    __table_args__ = (Index("idx_job", "job_id"), Index("idx_shot", "shot_id"))


class Timeline(Base, TimestampMixin):
    __tablename__ = "timelines"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("projects.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(100), default="主时间轴")
    version: Mapped[int] = mapped_column(Integer, default=1)
    resolution: Mapped[str] = mapped_column(String(20), default="1080p")
    fps: Mapped[int] = mapped_column(Integer, default=30)
    status: Mapped[str] = mapped_column(
        Enum("draft", "confirmed", "archived", name="timeline_status"), default="draft"
    )
    created_by: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    __table_args__ = (Index("idx_project", "project_id", "version"),)


class TimelineTrack(Base, TimestampMixin):
    __tablename__ = "timeline_tracks"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    timeline_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("timelines.id"), nullable=False)
    type: Mapped[str] = mapped_column(
        Enum("video", "voice", "bgm", "subtitle", name="track_type"), nullable=False
    )
    track_no: Mapped[int] = mapped_column(Integer, default=1)
    name: Mapped[str] = mapped_column(String(100), default="")
    muted: Mapped[bool] = mapped_column(Boolean, default=False)
    locked: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (UniqueConstraint("timeline_id", "track_no", name="uq_timeline_track"),)


class TimelineClip(Base, TimestampMixin):
    __tablename__ = "timeline_clips"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    timeline_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("timelines.id"), nullable=False)
    track_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("timeline_tracks.id"), nullable=False)
    clip_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("clips.id"), nullable=True)
    asset_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    start_ms: Mapped[int] = mapped_column(BigInteger, default=0)
    duration_ms: Mapped[int] = mapped_column(BigInteger, default=5000)
    text_content: Mapped[str] = mapped_column(Text, default="")
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    __table_args__ = (
        Index("idx_timeline_start", "timeline_id", "start_ms"),
        Index("idx_track", "track_id"),
    )


class ExportPackage(Base, TimestampMixin):
    __tablename__ = "export_packages"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("projects.id"), nullable=False)
    timeline_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("timelines.id"), nullable=False)
    type: Mapped[str] = mapped_column(Enum("mp4", "jianying", name="export_type"), nullable=False)
    status: Mapped[str] = mapped_column(
        Enum("QUEUED", "RUNNING", "SUCCEEDED", "FAILED", name="export_status"), default="QUEUED"
    )
    target_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    file_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    file_size: Mapped[int] = mapped_column(BigInteger, default=0)
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    __table_args__ = (Index("idx_project_type", "project_id", "type"),)


class ModelProvider(Base, TimestampMixin):
    __tablename__ = "model_providers"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    scope: Mapped[str] = mapped_column(
        Enum("global", "user", "project", name="provider_scope"), default="global"
    )
    owner_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"), nullable=True)
    project_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("projects.id"), nullable=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    platform: Mapped[str] = mapped_column(String(50), default="custom")
    base_url: Mapped[str] = mapped_column(String(500), default="")
    api_key_encrypted: Mapped[str] = mapped_column(Text, default="")
    capabilities: Mapped[list] = mapped_column(JSON, default=list)
    headers: Mapped[dict] = mapped_column(JSON, default=dict)
    timeout_sec: Mapped[int] = mapped_column(Integer, default=60)
    retry_policy: Mapped[dict] = mapped_column(JSON, default=dict)
    rate_limit: Mapped[dict] = mapped_column(JSON, default=dict)
    cost_hint: Mapped[dict] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (
        Index("idx_scope_owner", "scope", "owner_id"),
        Index("idx_project", "project_id"),
    )


class ModelConfig(Base, TimestampMixin):
    __tablename__ = "model_configs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    provider_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("model_providers.id"), nullable=False)
    scope: Mapped[str] = mapped_column(
        Enum("global", "user", "project", name="config_scope"), default="global"
    )
    owner_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"), nullable=True)
    project_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("projects.id"), nullable=True)
    model_name: Mapped[str] = mapped_column(String(100), default="")
    capability: Mapped[str] = mapped_column(String(30), default="text")
    default_params: Mapped[dict] = mapped_column(JSON, default=dict)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    __table_args__ = (Index("idx_provider_scope", "provider_id", "scope"),)


class UsageLog(Base, TimestampMixin):
    __tablename__ = "usage_logs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    project_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("projects.id"), nullable=True)
    user_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"), nullable=True)
    job_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("generation_jobs.id"), nullable=True)
    provider_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("model_providers.id"), nullable=True
    )
    model_name: Mapped[str] = mapped_column(String(100), default="")
    capability: Mapped[str] = mapped_column(String(30), default="text")
    token_in: Mapped[int] = mapped_column(Integer, default=0)
    token_out: Mapped[int] = mapped_column(Integer, default=0)
    generated_sec: Mapped[float] = mapped_column(DECIMAL(8, 2), default=0)
    estimated_cost: Mapped[float] = mapped_column(DECIMAL(12, 4), default=0)
    currency: Mapped[str] = mapped_column(String(3), default="CNY")
    __table_args__ = (
        Index("idx_project_created", "project_id", "created_at"),
        Index("idx_provider", "provider_id"),
        Index("idx_user", "user_id"),
    )


class AuditLog(Base, TimestampMixin):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    project_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("projects.id"), nullable=True)
    actor_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(100), default="")
    target_type: Mapped[str] = mapped_column(String(50), default="")
    target_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    before_json: Mapped[dict] = mapped_column(JSON, default=dict)
    after_json: Mapped[dict] = mapped_column(JSON, default=dict)
    sync_batch_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("sync_batches.id"), nullable=True
    )
    __table_args__ = (
        Index("idx_project_action", "project_id", "action"),
        Index("idx_target", "target_type", "target_id"),
        Index("idx_created", "created_at"),
    )


class SyncBatch(Base, TimestampMixin):
    __tablename__ = "sync_batches"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("projects.id"), nullable=False)
    triggered_by: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    trigger_type: Mapped[str] = mapped_column(
        Enum("asset", "shot", "style", name="sync_trigger_type"), default="asset"
    )
    trigger_id: Mapped[int] = mapped_column(BigInteger, default=0)
    strategy: Mapped[str] = mapped_column(
        Enum("auto", "confirm", "pin", name="sync_strategy"), default="confirm"
    )
    affected_shot_count: Mapped[int] = mapped_column(Integer, default=0)
    affected_shot_ids: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(
        Enum("PENDING", "RUNNING", "DONE", "ROLLED_BACK", "FAILED", name="sync_status"),
        default="PENDING",
    )
    __table_args__ = (Index("idx_project_status", "project_id", "status"),)


class CanvasGraph(Base, TimestampMixin):
    __tablename__ = "canvas_graphs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    project_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("projects.id"), nullable=True)
    name: Mapped[str] = mapped_column(String(100), default="主画布")
    nodes_json: Mapped[list] = mapped_column(JSON, default=list)
    edges_json: Mapped[list] = mapped_column(JSON, default=list)
    version: Mapped[int] = mapped_column(Integer, default=1)
    is_template: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    __table_args__ = (Index("idx_project_template", "project_id", "is_template"),)


class AppSetting(Base, TimestampMixin):
    __tablename__ = "app_settings"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    value: Mapped[dict] = mapped_column(JSON, default=dict)

