import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from fastapi import HTTPException

from app.db import Base
from app.models import AppSetting, ModelConfig, ModelProvider, UsageLog, User
from app.routers.model_providers import ProviderOrderIn, _infer_capabilities, delete_provider, save_provider_order


class ProviderDeletionTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        self.tables = [User.__table__, ModelProvider.__table__, ModelConfig.__table__, AppSetting.__table__, UsageLog.__table__]
        Base.metadata.create_all(self.engine, tables=self.tables)
        self.db = Session(self.engine)
        self.user = User(id=1, email="admin@example.test", password_hash="x", role="admin", status=1)
        self.provider = ModelProvider(
            id=1, scope="global", name="阿里百炼", platform="bailian", base_url="https://example.test",
            api_key_encrypted="secret", capabilities=["text"], enabled=True,
        )
        self.db.add_all([self.user, self.provider])
        self.db.flush()
        self.config = ModelConfig(id=1, provider_id=1, scope="global", model_name="qwen-plus", capability="text")
        self.usage = UsageLog(id=1, provider_id=1, model_name="qwen-plus", capability="text")
        self.db.add_all([self.config, self.usage,
                         AppSetting(id=1, key="default_provider", value={"provider_id": 1, "platform": "bailian"}),
                         AppSetting(id=2, key="model_selections:1", value={"text": {"provider_id": 1, "model_name": "qwen-plus"}})])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        Base.metadata.drop_all(self.engine, tables=self.tables)
        self.engine.dispose()

    def test_deletes_preset_and_cleans_model_choices_preserving_usage_history(self):
        result = delete_provider(1, self.db, self.user)

        self.assertTrue(result["ok"])
        self.assertIsNone(self.db.get(ModelProvider, 1))
        self.assertIsNone(self.db.get(ModelConfig, 1))
        self.assertIsNone(self.db.get(UsageLog, 1).provider_id)
        self.assertEqual(self.db.query(AppSetting).filter_by(key="default_provider").one().value, {})
        self.assertEqual(self.db.query(AppSetting).filter_by(key="model_selections:1").one().value, {})

    def test_provider_order_is_persisted_and_completes_omitted_ids_stably(self):
        self.db.add(ModelProvider(
            id=2, scope="global", name="DeepSeek", platform="deepseek", base_url="https://example.test",
            capabilities=["text"], enabled=True,
        ))
        self.db.commit()

        result = save_provider_order(ProviderOrderIn(provider_ids=[2]), self.db, self.user)

        self.assertEqual(result["provider_ids"], [2, 1])
        saved = self.db.query(AppSetting).filter_by(key="provider_order:1").one()
        self.assertEqual(saved.value, [2, 1])

    def test_non_admin_cannot_delete_global_provider(self):
        regular_user = User(id=2, email="user@example.test", password_hash="x", role="user", status=1)
        self.db.add(regular_user)
        self.db.commit()

        with self.assertRaises(HTTPException) as error:
            delete_provider(1, self.db, regular_user)

        self.assertEqual(error.exception.status_code, 403)
        self.assertIsNotNone(self.db.get(ModelProvider, 1))

    def test_catalog_inference_keeps_seedance_mixed_model_types_separate(self):
        self.assertIn("video", _infer_capabilities("flux-3-video-t2v"))
        self.assertEqual(_infer_capabilities("deepseek/deepseek-v4-flash"), ["text"])


if __name__ == "__main__":
    unittest.main()
