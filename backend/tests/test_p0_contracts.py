"""Small deterministic regression tests for P0 validation and provider precedence."""
from types import SimpleNamespace
import unittest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fastapi import HTTPException

from app.routers.scripts import _validate_upload_filename
from app.routers.projects import router as projects_router
from app.routers.timeline import router as timeline_router
from app.routers.generation import router as generation_router
from app.routers.model_providers import PLATFORM_PRESETS, _infer_capabilities
from app.routers.canvas import _validate_graph, default_graph
from app.db import Base
from app.models import AppSetting, ModelConfig, ModelProvider
from app.services.gateway import _provider_supports, provider_priority, resolve_provider


class UploadContractTests(unittest.TestCase):
    def test_accepts_supported_case_insensitive_extensions(self):
        self.assertEqual(_validate_upload_filename("story.TXT"), "story.TXT")
        self.assertEqual(_validate_upload_filename("story.md"), "story.md")
        self.assertEqual(_validate_upload_filename("story.docx"), "story.docx")

    def test_rejects_unsupported_extension(self):
        with self.assertRaises(HTTPException) as caught:
            _validate_upload_filename("story.pdf")
        self.assertEqual(caught.exception.status_code, 415)

    def test_rejects_missing_filename(self):
        with self.assertRaises(HTTPException) as caught:
            _validate_upload_filename("")
        self.assertEqual(caught.exception.status_code, 415)


class ProviderPrecedenceTests(unittest.TestCase):
    def test_deepseek_is_available_as_prd_default_provider_preset(self):
        preset = PLATFORM_PRESETS["deepseek"]
        self.assertEqual(preset["models"]["text"], "deepseek-chat")
        self.assertEqual(preset["base_url"], "https://api.deepseek.com/v1")

    def test_discovered_model_capabilities_are_inferred_by_model_id(self):
        self.assertEqual(_infer_capabilities("qwen-plus"), ["text"])
        self.assertIn("image", _infer_capabilities("wanx2.1-t2i-turbo"))
        self.assertIn("video", _infer_capabilities("wan2.6-t2v"))
        self.assertIn("tts", _infer_capabilities("cosyvoice-v2"))

    def test_scope_precedes_global_default_provider(self):
        project_provider = SimpleNamespace(scope="project", id=30)
        user_provider = SimpleNamespace(scope="user", id=20)
        global_default = SimpleNamespace(scope="global", id=10)

        ordered = sorted(
            [project_provider, user_provider, global_default],
            key=lambda item: provider_priority(item, default_id=10),
        )
        self.assertEqual([item.id for item in ordered], [30, 20, 10])

    def test_default_breaks_ties_only_within_scope(self):
        global_other = SimpleNamespace(scope="global", id=11)
        global_default = SimpleNamespace(scope="global", id=10)
        ordered = sorted(
            [global_other, global_default],
            key=lambda item: provider_priority(item, default_id=10),
        )
        self.assertEqual([item.id for item in ordered], [10, 11])

    def test_text_only_provider_does_not_claim_image_capability(self):
        deepseek = SimpleNamespace(id=1, capabilities=["text"])
        bailian = SimpleNamespace(id=2, capabilities=["text", "image", "video", "tts"])
        self.assertTrue(_provider_supports(None, deepseek, "text"))
        self.assertFalse(_provider_supports(None, deepseek, "image"))
        self.assertTrue(_provider_supports(None, bailian, "image"))


class ProjectEpisodeRouteTests(unittest.TestCase):
    def test_project_episodes_compatibility_route_is_registered(self):
        paths = {
            (route.path, method)
            for route in projects_router.routes
            for method in (getattr(route, "methods", None) or set())
        }
        self.assertIn(("/projects/{project_id}/episodes", "GET"), paths)

    def test_timeline_editor_management_routes_are_registered(self):
        routes = {
            (route.path, method)
            for route in timeline_router.routes
            for method in (getattr(route, "methods", None) or set())
        }
        self.assertIn(("/timelines/{timeline_id}", "DELETE"), routes)
        self.assertIn(("/timeline-media/{media_id}", "DELETE"), routes)
        generation_routes = {
            (route.path, method)
            for route in generation_router.routes
            for method in (getattr(route, "methods", None) or set())
        }
        self.assertIn(("/clips/{clip_id}", "DELETE"), generation_routes)

    def test_capability_model_selections_resolve_independently(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine, tables=[ModelProvider.__table__, ModelConfig.__table__, AppSetting.__table__])
        with Session(engine) as db:
            deepseek = ModelProvider(
                id=1, scope="global", name="DeepSeek", platform="deepseek",
                base_url="https://example.test", api_key_encrypted="encrypted", capabilities=["text"], enabled=True,
            )
            minimax = ModelProvider(
                id=2, scope="global", name="MiniMax", platform="minimax",
                base_url="https://example.test", api_key_encrypted="encrypted", capabilities=["video"], enabled=True,
            )
            project_model = ModelProvider(
                id=3, scope="project", project_id=77, name="项目文本模型", platform="custom",
                base_url="https://example.test", api_key_encrypted="encrypted", capabilities=["text"], enabled=True,
            )
            db.add_all([deepseek, minimax, project_model])
            db.flush()
            db.add_all([
                ModelConfig(id=1, provider_id=1, scope="global", model_name="deepseek-reasoner", capability="text"),
                ModelConfig(id=2, provider_id=2, scope="global", model_name="MiniMax-H3", capability="video"),
                ModelConfig(id=3, provider_id=3, scope="project", project_id=77, model_name="project-text", capability="text"),
                AppSetting(id=1, key="model_selections:9", value={
                    "text": {"provider_id": 1, "model_name": "deepseek-reasoner"},
                    "video": {"provider_id": 2, "model_name": "MiniMax-H3"},
                }),
            ])
            db.commit()

            text = resolve_provider(db, "text", user_id=9)
            video = resolve_provider(db, "video", user_id=9)

            self.assertEqual((text.provider.id, text.model_name), (1, "deepseek-reasoner"))
            self.assertEqual((video.provider.id, video.model_name), (2, "MiniMax-H3"))
            project_text = resolve_provider(db, "text", project_id=77, user_id=9)
            self.assertEqual((project_text.provider.id, project_text.model_name), (3, "project-text"))
        Base.metadata.drop_all(engine, tables=[ModelProvider.__table__, ModelConfig.__table__, AppSetting.__table__])


class CanvasGraphContractTests(unittest.TestCase):
    def test_default_graph_is_valid(self):
        nodes, edges = default_graph()
        _validate_graph(nodes, edges)

    def test_valid_branch_and_duplicate_node_types_are_supported(self):
        nodes = [
            {"id": "i1", "type": "input"},
            {"id": "s1", "type": "script"},
            {"id": "s2", "type": "script"},
            {"id": "p1", "type": "parse"},
        ]
        edges = [
            {"id": "e1", "source": "i1", "target": "s1"},
            {"id": "e2", "source": "i1", "target": "s2"},
            {"id": "e3", "source": "s1", "target": "p1"},
            {"id": "e4", "source": "s2", "target": "p1"},
        ]
        _validate_graph(nodes, edges)

    def test_same_type_nodes_can_branch_but_cycles_are_rejected(self):
        nodes = [
            {"id": "s1", "type": "script"},
            {"id": "s2", "type": "script"},
            {"id": "p1", "type": "parse"},
        ]
        _validate_graph(nodes, [
            {"source": "s1", "target": "s2"},
            {"source": "s2", "target": "p1"},
        ])
        with self.assertRaises(HTTPException):
            _validate_graph(nodes[:2], [
                {"source": "s1", "target": "s2"},
                {"source": "s2", "target": "s1"},
            ])

    def test_malformed_graph_payload_is_a_client_error(self):
        for nodes, edges in [([None], []), ([{"id": "n1", "type": "input"}], [None])]:
            with self.subTest(nodes=nodes, edges=edges), self.assertRaises(HTTPException) as caught:
                _validate_graph(nodes, edges)
            self.assertEqual(caught.exception.status_code, 422)

    def test_rejects_invalid_direction_or_unknown_endpoint(self):
        with self.assertRaises(HTTPException):
            _validate_graph(
                [{"id": "script", "type": "script"}, {"id": "input", "type": "input"}],
                [{"source": "script", "target": "input"}],
            )
        with self.assertRaises(HTTPException):
            _validate_graph([{"id": "input", "type": "input"}], [{"source": "input", "target": "missing"}])


if __name__ == "__main__":
    unittest.main()
