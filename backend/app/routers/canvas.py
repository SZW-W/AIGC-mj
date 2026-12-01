import asyncio
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user, require_project_role
from ..models import CanvasGraph, Project, User
from ..services.events import manager
from ..utils import serialize

router = APIRouter(prefix="/canvas", tags=["智能画布"])

NODE_ORDER = ["input", "script", "parse", "asset", "storyboard", "generation", "editor", "export"]
NODE_LABELS = {
    "input": "输入",
    "script": "剧本",
    "parse": "解析",
    "asset": "资产",
    "storyboard": "分镜",
    "generation": "生成",
    "editor": "编辑",
    "export": "导出",
}


class GraphIn(BaseModel):
    project_id: int
    name: str = "主画布"
    nodes: list = []
    edges: list = []


class GraphPatch(BaseModel):
    name: str | None = None
    nodes: list | None = None
    edges: list | None = None


class RunIn(BaseModel):
    node_ids: list[str] | None = None
    with_downstream: bool = False


def default_graph() -> tuple[list, list]:
    nodes = []
    for i, node_type in enumerate(NODE_ORDER):
        nodes.append(
            {
                "id": f"n-{node_type}",
                "type": node_type,
                "label": NODE_LABELS[node_type],
                "position": {"x": 80 + (i % 4) * 240, "y": 120 + (i // 4) * 180},
                "status": "idle",
                "config": {},
            }
        )
    edges = [
        {"id": f"e-{NODE_ORDER[i]}-{NODE_ORDER[i + 1]}", "source": f"n-{NODE_ORDER[i]}", "target": f"n-{NODE_ORDER[i + 1]}"}
        for i in range(len(NODE_ORDER) - 1)
    ]
    return nodes, edges


def _validate_edges(edges: list) -> None:
    index = {f"n-{t}": i for i, t in enumerate(NODE_ORDER)}
    for edge in edges:
        source = edge.get("source")
        target = edge.get("target")
        if source not in index or target not in index:
            raise HTTPException(
                status_code=422, detail={"code": "ERR_VALIDATION_FAILED", "message": f"非法节点连线：{source} -> {target}"}
            )
        if index[target] <= index[source]:
            raise HTTPException(
                status_code=422,
                detail={"code": "ERR_VALIDATION_FAILED", "message": "连线必须按 输入→剧本→解析→资产→分镜→生成→编辑→导出 方向"},
            )


@router.get("/graphs")
def get_graph(project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_project_role(db, project_id, user)
    graph = (
        db.query(CanvasGraph)
        .filter(CanvasGraph.project_id == project_id, CanvasGraph.is_template.is_(False))
        .order_by(CanvasGraph.version.desc())
        .first()
    )
    if not graph:
        nodes, edges = default_graph()
        graph = CanvasGraph(
            project_id=project_id, name="主画布", nodes_json=nodes, edges_json=edges,
            version=1, is_template=False, created_by=user.id,
        )
        db.add(graph)
        db.commit()
        db.refresh(graph)
    data = serialize(graph)
    data["nodes"] = graph.nodes_json
    data["edges"] = graph.edges_json
    return data


@router.post("/graphs")
def create_graph(payload: GraphIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_project_role(db, payload.project_id, user, ("owner", "editor"))
    _validate_edges(payload.edges or [])
    graph = CanvasGraph(
        project_id=payload.project_id,
        name=payload.name,
        nodes_json=payload.nodes or default_graph()[0],
        edges_json=payload.edges or default_graph()[1],
        version=1,
        is_template=False,
        created_by=user.id,
    )
    db.add(graph)
    db.commit()
    db.refresh(graph)
    return serialize(graph)


@router.get("/graphs/{graph_id}")
def get_graph_detail(graph_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    graph = db.get(CanvasGraph, graph_id)
    if not graph:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "画布不存在"})
    if graph.project_id:
        require_project_role(db, graph.project_id, user)
    data = serialize(graph)
    data["nodes"] = graph.nodes_json
    data["edges"] = graph.edges_json
    return data


@router.patch("/graphs/{graph_id}")
def update_graph(
    graph_id: int, payload: GraphPatch, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    graph = db.get(CanvasGraph, graph_id)
    if not graph:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "画布不存在"})
    require_project_role(db, graph.project_id, user, ("owner", "editor"))
    if payload.edges is not None:
        _validate_edges(payload.edges)
        graph.edges_json = payload.edges
    if payload.nodes is not None:
        graph.nodes_json = payload.nodes
    if payload.name is not None:
        graph.name = payload.name
    graph.version = (graph.version or 1) + 1
    db.commit()
    data = serialize(graph)
    data["nodes"] = graph.nodes_json
    data["edges"] = graph.edges_json
    return data


@router.post("/graphs/{graph_id}/run")
async def run_graph(
    graph_id: int, payload: RunIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    graph = db.get(CanvasGraph, graph_id)
    if not graph:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "画布不存在"})
    require_project_role(db, graph.project_id, user, ("owner", "editor"))
    nodes = list(graph.nodes_json or [])
    if payload.node_ids:
        selected = set(payload.node_ids)
        if payload.with_downstream:
            adjacency: dict[str, list[str]] = {}
            for edge in graph.edges_json or []:
                adjacency.setdefault(edge.get("source"), []).append(edge.get("target"))
            stack = list(selected)
            while stack:
                current = stack.pop()
                for nxt in adjacency.get(current, []):
                    if nxt not in selected:
                        selected.add(nxt)
                        stack.append(nxt)
        targets = selected
    else:
        targets = {n.get("id") for n in nodes}

    run_id = uuid.uuid4().hex[:12]
    for node in nodes:
        if node.get("id") in targets:
            node["status"] = "success"
            node["last_run"] = run_id
    graph.nodes_json = nodes
    graph.version = (graph.version or 1) + 1
    db.commit()
    if graph.project_id:
        await manager.broadcast(
            graph.project_id, "canvas.run",
            {"graph_id": graph.id, "run_id": run_id, "node_ids": sorted(targets)},
        )
    return {"run_id": run_id, "nodes": nodes, "ran": sorted(targets)}


@router.post("/graphs/{graph_id}/save-template")
def save_template(graph_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    graph = db.get(CanvasGraph, graph_id)
    if not graph:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "画布不存在"})
    require_project_role(db, graph.project_id, user, ("owner", "editor"))
    template = CanvasGraph(
        project_id=None,
        name=f"{graph.name}-模板",
        nodes_json=graph.nodes_json,
        edges_json=graph.edges_json,
        version=1,
        is_template=True,
        created_by=user.id,
    )
    db.add(template)
    db.commit()
    db.refresh(template)
    return serialize(template)


@router.get("/templates")
def list_templates(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(CanvasGraph).filter(CanvasGraph.is_template.is_(True)).order_by(CanvasGraph.id.desc()).all()
    return [serialize(r) for r in rows]
