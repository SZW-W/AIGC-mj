"""剧本服务：灵感/小说 → 分场剧本；SSE 流式；结构化落库；实体草稿生成。"""
from __future__ import annotations

import asyncio
import json
import re
from typing import AsyncIterator

from sqlalchemy.orm import Session

from ..config import settings
from ..models import EntityDraft, Episode, Project, Scene, Script
from . import gateway

MAX_EPISODES_PER_GENERATION = 6


def _extract_json(text: str) -> dict | None:
    if not text:
        return None
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidate = fenced.group(1) if fenced else None
    if candidate is None:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            candidate = text[start : end + 1]
    if not candidate:
        return None
    try:
        data = json.loads(candidate)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        return None


def build_messages(inspiration: str, novel_text: str, params: dict) -> list[dict]:
    episode_count = min(int(params.get("episode_count") or 3), MAX_EPISODES_PER_GENERATION)
    aspect = params.get("aspect_ratio", "9:16")
    profile = params.get("style_profile") or {}
    style = profile.get("style") or params.get("style", "国风漫剧")
    style_lines = [f"整体视觉风格：{style}"]
    for key, label in (
        ("character_style", "人物造型"), ("costume_style", "服装"),
        ("scene_style", "场景"), ("prop_style", "道具"), ("storyboard_style", "分镜画面"),
    ):
        if profile.get(key):
            style_lines.append(f"{label}风格：{profile[key]}")
    if profile.get("negative_prompt"):
        style_lines.append(f"全局避免：{profile['negative_prompt']}")
    style_instructions = "\n".join(style_lines)
    source = f"参考小说节选：\n{novel_text[:6000]}" if novel_text else f"一句话灵感：{inspiration}"
    system = (
        "你是专业漫剧编剧与分镜策划，请输出严格 JSON（不要 Markdown 代码块、不要多余解释）。"
    )
    user = f"""请据此创作 {episode_count} 集分场剧本。画幅：{aspect}。
视觉设定（需贯穿剧本描述和后续可视化资产）：
{style_instructions}
请让人物外观、服饰、场景与道具描述符合各自风格，且同一角色跨场保持造型一致。
{source}

输出 JSON 结构：
{{
  "title": "剧本标题",
  "logline": "一句话故事线",
  "entities": [
    {{"type": "character|scene|prop|costume|voice", "name": "实体名", "aliases": [], "description": "描述", "confidence": 0.95}}
  ],
  "episodes": [
    {{
      "episode_no": 1,
      "title": "分集标题",
      "synopsis": "本集梗概",
      "scenes": [
        {{
          "scene_no": 1,
          "location": "地点",
          "time_of_day": "夜/日/黄昏",
          "characters": ["人物名"],
          "props": ["道具名"],
          "costumes": ["服装名"],
          "description": "画面与动作描述，150字以内",
          "dialogues": [{{"role": "人物名", "line": "台词"}}]
        }}
      ]
    }}
  ]
}}
要求：每集 3-5 场；人物/场景/道具/服装/音色命名前后一致；每场至少 1 句台词。"""
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _scene_text(scene: dict) -> str:
    lines = []
    for d in scene.get("dialogues") or []:
        if isinstance(d, dict) and d.get("line"):
            lines.append(f"{d.get('role', '')}：{d['line']}")
    return "\n".join(lines)


def demo_script(inspiration: str, params: dict) -> dict:
    """无密钥/调用失败时的确定性演示剧本，保证流程可跑通。"""
    count = min(max(int(params.get("episode_count") or 3), 3), MAX_EPISODES_PER_GENERATION)
    seed = (inspiration or "少年剑客闯入宗门禁地，揭开身世之谜").strip()
    style = params.get("style", "国风漫剧")
    cast = ["沈青禾", "萧无衣", "老执事", "玄冥长老"]
    locations = ["宗门大殿", "后山竹林", "藏经阁", "断崖古井"]
    props = ["青铜古剑", "残破剑谱", "血色玉佩"]
    costumes = ["青衫", "玄纹长袍", "赤红战衣"]
    episodes = []
    for ep in range(1, count + 1):
        scenes = []
        scene_count = 4
        for sc in range(1, scene_count + 1):
            location = locations[(ep + sc) % len(locations)]
            hero = cast[(sc - 1) % 2]
            rival = cast[2 + (ep % 2)]
            scenes.append(
                {
                    "scene_no": sc,
                    "location": location,
                    "time_of_day": "夜" if sc % 2 else "黄昏",
                    "characters": [hero, rival],
                    "props": [props[(ep + sc) % len(props)]],
                    "costumes": [costumes[(ep + sc) % len(costumes)]],
                    "description": (
                        f"{location}，{hero}与{rival}对峙。围绕「{seed[:18]}」的悬念在第 {ep} 集"
                        f"第 {sc} 场推向高潮，刀光与符箓交错，情绪由压抑转为爆发。"
                    ),
                    "dialogues": [
                        {"role": hero, "line": f"第{ep}集第{sc}场，这一剑，我等了太久。"},
                        {"role": rival, "line": "你以为凭一柄残剑，就能改写结局？"},
                    ],
                }
            )
        episodes.append(
            {
                "episode_no": ep,
                "title": f"第{ep}集 · {['初入宗门', '夜探藏经阁', '古井剑鸣', '断崖对决', '身世之谜', '终局之前'][(ep - 1) % 6]}",
                "synopsis": f"{seed[:24]}……本集围绕核心悬念推进，主角在{locations[ep % len(locations)]}获得关键线索。",
                "scenes": scenes,
            }
        )
    entities = (
        [{"type": "character", "name": n, "aliases": [], "description": f"{n}，主要角色", "confidence": 0.96} for n in cast]
        + [{"type": "character", "name": "沈青禾", "aliases": ["青禾"], "description": "女主，身负剑冢血脉", "confidence": 0.95}]
        + [{"type": "scene", "name": n, "aliases": [], "description": f"场景：{n}", "confidence": 0.93} for n in locations]
        + [{"type": "prop", "name": n, "aliases": [], "description": f"关键道具：{n}", "confidence": 0.9} for n in props]
        + [{"type": "costume", "name": n, "aliases": [], "description": f"服装：{n}", "confidence": 0.88} for n in costumes]
        + [{"type": "voice", "name": "沈青禾-清冷女声", "aliases": [], "description": "TTS 音色，清冷坚定", "confidence": 0.86}]
    )
    return {
        "title": seed[:30] or "未命名漫剧",
        "logline": seed,
        "style": style,
        "entities": entities,
        "episodes": episodes,
        "demo": True,
    }


def demo_narration(script: dict) -> str:
    parts = [f"《{script['title']}》\n故事线：{script['logline']}\n"]
    for ep in script.get("episodes") or []:
        parts.append(f"第{ep['episode_no']}集 {ep.get('title', '')}\n{ep.get('synopsis', '')}\n")
        for sc in ep.get("scenes") or []:
            parts.append(
                f"  第{sc['scene_no']}场 · {sc.get('location', '')} · {sc.get('time_of_day', '')}\n"
                f"  {sc.get('description', '')}\n  {_scene_text(sc)}\n"
            )
    return "\n".join(parts)


def normalize_script(data: dict, inspiration: str, params: dict) -> dict:
    if not isinstance(data, dict) or not data.get("episodes"):
        return demo_script(inspiration, params)
    data.setdefault("title", (inspiration or "未命名漫剧")[:30])
    data.setdefault("logline", inspiration)
    for i, ep in enumerate(data.get("episodes") or [], start=1):
        ep.setdefault("episode_no", i)
        ep.setdefault("title", f"第{i}集")
        ep.setdefault("synopsis", "")
        for j, sc in enumerate(ep.get("scenes") or [], start=1):
            sc.setdefault("scene_no", j)
            sc.setdefault("location", "")
            sc.setdefault("time_of_day", "")
            sc.setdefault("description", "")
            sc.setdefault("characters", [])
            sc.setdefault("props", [])
            sc.setdefault("costumes", [])
            sc.setdefault("dialogues", [])
    return data


def persist_script(db: Session, script: Script, data: dict) -> None:
    script.content_json = data
    db.query(Episode).filter(Episode.script_id == script.id).delete()
    for ep in data.get("episodes") or []:
        episode = Episode(
            script_id=script.id,
            project_id=script.project_id,
            episode_no=int(ep.get("episode_no") or 1),
            title=str(ep.get("title") or "")[:200],
            synopsis=str(ep.get("synopsis") or ""),
        )
        db.add(episode)
        db.flush()
        for sc in ep.get("scenes") or []:
            db.add(
                Scene(
                    episode_id=episode.id,
                    project_id=script.project_id,
                    scene_no=int(sc.get("scene_no") or 1),
                    location=str(sc.get("location") or "")[:200],
                    time_of_day=str(sc.get("time_of_day") or "")[:50],
                    description=str(sc.get("description") or ""),
                    characters=sc.get("characters") or [],
                    props=sc.get("props") or [],
                    costumes=sc.get("costumes") or [],
                    dialogues=sc.get("dialogues") or [],
                    source_ref="script",
                )
            )
    db.commit()


async def stream_generate(
    db: Session,
    project: Project,
    user_id: int,
    inspiration: str,
    novel_text: str,
    params: dict,
) -> AsyncIterator[str]:
    def sse(event: str, data: dict) -> str:
        return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

    script = Script(
        project_id=project.id,
        title=(inspiration or "未命名漫剧")[:200],
        source_type="novel" if novel_text else "inspiration",
        content_json={},
        status="draft",
        created_by=user_id,
    )
    db.add(script)
    db.commit()
    db.refresh(script)

    yield sse("meta", {"script_id": script.id, "project_id": project.id})

    provider = None
    resolved = None
    try:
        resolved = gateway.resolve_provider(db, "text", project_id=project.id, user_id=user_id)
        provider = resolved.provider
    except Exception:
        resolved = None

    full_text = ""
    fallback_used = False
    model_called_ok = False
    if resolved and resolved.api_key:
        try:
            messages = build_messages(inspiration, novel_text, params)
            stream = await gateway.chat_completion(
                resolved, messages, temperature=float(params.get("temperature", 0.8)), max_tokens=8000, stream=True
            )
            async for chunk in stream:  # type: ignore[union-attr]
                full_text += chunk
                yield sse("chunk", {"text": chunk})
            model_called_ok = True
        except Exception as exc:  # noqa: BLE001
            yield sse("notice", {"message": f"主模型调用失败，已切换演示生成器：{exc}"})
            fallback_used = True

    data = _extract_json(full_text) if full_text else None
    if data is None:
        fallback_used = True
        data = demo_script(inspiration, params)
        narration = demo_narration(data)
        for i in range(0, len(narration), 40):
            yield sse("chunk", {"text": narration[i : i + 40]})
            await asyncio.sleep(0.02)

    data = normalize_script(data, inspiration, params)
    script.title = str(data.get("title") or script.title)[:200]
    persist_script(db, script, data)

    if provider is not None and model_called_ok:
        token_in = gateway.rough_tokens(inspiration + novel_text)
        token_out = gateway.rough_tokens(full_text) if full_text else gateway.rough_tokens(json.dumps(data, ensure_ascii=False))
        gateway.record_usage(
            db, provider, "text", resolved.model_name, project_id=project.id,
            user_id=user_id, token_in=token_in, token_out=token_out,
        )

    yield sse(
        "done",
        {
            "script_id": script.id,
            "episode_count": len(data.get("episodes") or []),
            "demo": bool(data.get("demo") or fallback_used),
        },
    )
