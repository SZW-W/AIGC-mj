"""WebSocket 连接管理与事件广播。"""
from __future__ import annotations

import asyncio
import json
from collections import defaultdict

from fastapi import WebSocket


class ConnectionManager:
    def __init__(self) -> None:
        self.connections: dict[int, list[WebSocket]] = defaultdict(list)
        self.loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self) -> None:
        try:
            self.loop = asyncio.get_running_loop()
        except RuntimeError:
            self.loop = None

    async def connect(self, project_id: int, websocket: WebSocket) -> None:
        await websocket.accept()
        self.connections[project_id].append(websocket)

    def disconnect(self, project_id: int, websocket: WebSocket) -> None:
        if websocket in self.connections.get(project_id, []):
            self.connections[project_id].remove(websocket)

    async def broadcast(self, project_id: int, event: str, data: dict) -> None:
        message = json.dumps({"event": event, "data": data}, ensure_ascii=False)
        dead: list[WebSocket] = []
        for ws in list(self.connections.get(project_id, [])):
            try:
                await ws.send_text(message)
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            self.disconnect(project_id, ws)

    def broadcast_threadsafe(self, project_id: int, event: str, data: dict) -> None:
        if self.loop and self.loop.is_running():
            asyncio.run_coroutine_threadsafe(self.broadcast(project_id, event, data), self.loop)


manager = ConnectionManager()
