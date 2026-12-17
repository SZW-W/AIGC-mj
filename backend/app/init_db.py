"""建库、建表与基础数据初始化。"""
from __future__ import annotations

import os

import pymysql
from sqlalchemy.orm import Session

from .config import settings
from .db import Base, SessionLocal, engine
from .models import ModelConfig, ModelProvider, PromptTemplate, User
from .security import encrypt_secret, hash_password


def ensure_database() -> None:
    conn = pymysql.connect(
        host=settings.MYSQL_HOST,
        port=settings.MYSQL_PORT,
        user=settings.MYSQL_USER,
        password=settings.MYSQL_PASSWORD,
        charset="utf8mb4",
        autocommit=True,
    )
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                f"CREATE DATABASE IF NOT EXISTS `{settings.MYSQL_DB}` "
                "DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
    finally:
        conn.close()


PLATFORM_SEED = [
    {
        "platform": "deepseek",
        "name": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "api_key": os.getenv("DEEPSEEK_API_KEY", ""),
        "capabilities": ["text"],
        "models": {"text": "deepseek-chat"},
        "cost_hint": {"text": {"input_per_1k": 0.002, "output_per_1k": 0.008}},
    },
    {
        "platform": "agnes",
        "name": "Agnes AI",
        "base_url": "https://apihub.agnes-ai.com/v1",
        "api_key": os.getenv("AGNES_API_KEY", ""),
        "capabilities": ["text", "image", "video"],
        "models": {"text": "agnes-3.0-flash", "image": "agnes-image-2.5-flash", "video": "agnes-video-2.5-flash"},
        "cost_hint": {
            "text": {"input_per_1k": 0.002, "output_per_1k": 0.006},
            "image": {"per_image": 0.08},
            "video": {"per_sec": 0.6},
        },
    },
    {
        "platform": "minimax",
        "name": "MiniMax",
        "base_url": "https://api.minimax.cn/v1",
        "api_key": "",
        "capabilities": ["text", "image", "video"],
        "models": {"text": "MiniMax-M3.1-Flash", "image": "MiniMax-H3-Image", "video": "MiniMax-H3"},
        "cost_hint": {
            "text": {"input_per_1k": 0.001, "output_per_1k": 0.002},
            "image": {"per_image": 0.05},
            "video": {"per_sec": 0.5},
        },
    },
    {
        "platform": "bailian",
        "name": "阿里百炼",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "api_key": "",
        "capabilities": ["text", "image", "video", "tts"],
        "models": {"text": "qwen-plus", "image": "wanx2.1-t2i-turbo", "video": "wan2.6-t2v", "tts": "cosyvoice-v2"},
        "cost_hint": {
            "text": {"input_per_1k": 0.004, "output_per_1k": 0.012},
            "image": {"per_image": 0.1},
            "video": {"per_sec": 0.7},
        },
    },
]


def seed(db: Session) -> None:
    if not db.query(User).filter(User.email == "demo@aigc.com").first():
        db.add(
            User(
                email="demo@aigc.com",
                password_hash=hash_password("demo1234"),
                display_name="演示账号",
                role="admin",
                status=1,
            )
        )
        db.commit()

    existing_platforms = {
        p.platform
        for p in db.query(ModelProvider).filter(ModelProvider.scope == "global").all()
    }
    for item in PLATFORM_SEED:
        if item["platform"] not in existing_platforms:
            provider = ModelProvider(
                scope="global",
                name=item["name"],
                platform=item["platform"],
                base_url=item["base_url"],
                api_key_encrypted=encrypt_secret(item["api_key"]),
                capabilities=item["capabilities"],
                headers={},
                timeout_sec=90,
                retry_policy={"max_retry": 3, "backoff": "exponential"},
                rate_limit={"project_concurrency": 5, "user_concurrency": 20},
                cost_hint=item["cost_hint"],
                enabled=True,
            )
            db.add(provider)
            db.flush()
            for capability, model_name in item["models"].items():
                db.add(
                    ModelConfig(
                        provider_id=provider.id, scope="global", model_name=model_name,
                        capability=capability, priority=0,
                    )
                )
    # Add newly supported catalog entries to already-seeded providers without
    # overwriting API keys or existing user configuration.
    for item in PLATFORM_SEED:
        provider = db.query(ModelProvider).filter(
            ModelProvider.scope == "global", ModelProvider.platform == item["platform"]
        ).first()
        if not provider:
            continue
        existing_configs = {
            (row.capability, row.model_name)
            for row in db.query(ModelConfig).filter(ModelConfig.provider_id == provider.id).all()
        }
        for capability, model_name in item["models"].items():
            if (capability, model_name) not in existing_configs:
                db.add(ModelConfig(
                    provider_id=provider.id, scope="global", model_name=model_name,
                    capability=capability, priority=0,
                ))
    db.commit()

    if not db.query(PromptTemplate).filter(PromptTemplate.project_id.is_(None)).first():
        templates = [
            {
                "name": "漫剧镜头通用",
                "type": "image",
                "content": "{style}，{shot_size}，{camera_move}，{action}。角色：{characters}。场景：{location}。高质量国漫风格，光影细腻。",
                "variables": ["style", "shot_size", "camera_move", "action", "characters", "location"],
            },
            {
                "name": "人物三视图",
                "type": "image",
                "content": "{name}，角色三视图，正视图/侧视图/背视图，面部特征一致，{description}，白底，高清设定图。",
                "variables": ["name", "description"],
            },
            {
                "name": "对白配音",
                "type": "tts",
                "content": "{voice_style}，情绪：{emotion}，语速：{speed}。台词：{line}",
                "variables": ["voice_style", "emotion", "speed", "line"],
            },
        ]
        admin = db.query(User).filter(User.email == "demo@aigc.com").first()
        for tpl in templates:
            db.add(
                PromptTemplate(
                    project_id=None, name=tpl["name"], type=tpl["type"], content=tpl["content"],
                    variables=tpl["variables"], created_by=admin.id if admin else None,
                )
            )
        db.commit()

    from .services import gateway

    if not gateway.get_app_setting(db, "default_provider"):
        preferred = (settings.DEFAULT_PROVIDER or "deepseek").lower()
        provider = db.query(ModelProvider).filter(ModelProvider.platform == preferred).first()
        if not provider:
            provider = db.query(ModelProvider).filter(ModelProvider.platform == "bailian").first()
        if provider:
            gateway.set_app_setting(
                db, "default_provider", {"provider_id": provider.id, "platform": provider.platform}
            )


def init_db() -> None:
    ensure_database()
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed(db)
    finally:
        db.close()
