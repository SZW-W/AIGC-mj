import tempfile
import unittest
from pathlib import Path

from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from app.db import Base
from app.models import Asset, AssetVersion, ModelConfig, ModelProvider, Project, UsageLog, User
from app.routers.projects import _detach_asset_versions
from app.routers.timeline import _project_stored_media
from app.services import gateway


class ProjectStorageAndUsageTests(unittest.TestCase):
    def test_asset_version_tree_can_be_purged_without_self_fk_1451(self):
        engine = create_engine("sqlite://")

        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")

        tables = [User.__table__, Project.__table__, Asset.__table__, AssetVersion.__table__]
        Base.metadata.create_all(engine, tables=tables)
        db = Session(engine)
        try:
            db.add(User(id=1, email="owner@example.test", password_hash="x", role="admin", status=1))
            db.flush()
            db.add(Project(id=10, owner_id=1, name="test", status="active"))
            db.flush()
            asset = Asset(id=1, project_id=10, type="character", name="Hero", current_version_id=2)
            db.add(asset)
            db.flush()
            db.add_all([
                AssetVersion(id=1, asset_id=1, version_no=1, parent_id=None, created_by=1),
                AssetVersion(id=2, asset_id=1, version_no=2, parent_id=1, created_by=1),
            ])
            db.commit()

            project_asset_ids = select(Asset.id).where(Asset.project_id == 10)
            _detach_asset_versions(db, project_asset_ids)
            db.query(AssetVersion).filter(AssetVersion.asset_id == 1).delete(synchronize_session=False)
            db.commit()

            self.assertEqual(db.query(AssetVersion).count(), 0)
            self.assertIsNone(db.get(Asset, 1).current_version_id)
        finally:
            db.close()
            Base.metadata.drop_all(engine, tables=tables)
            engine.dispose()

    def test_purge_detaches_cross_asset_version_references(self):
        engine = create_engine("sqlite://")

        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")

        tables = [User.__table__, Project.__table__, Asset.__table__, AssetVersion.__table__]
        Base.metadata.create_all(engine, tables=tables)
        db = Session(engine)
        try:
            db.add(User(id=1, email="owner@example.test", password_hash="x", role="admin", status=1))
            db.flush()
            db.add_all([
                Project(id=10, owner_id=1, name="purged", status="active"),
                Project(id=11, owner_id=1, name="other", status="active"),
            ])
            db.flush()
            db.add_all([
                Asset(id=1, project_id=10, type="character", name="Purged asset"),
                Asset(id=2, project_id=11, type="character", name="Other asset"),
            ])
            db.flush()
            db.add_all([
                AssetVersion(id=1, asset_id=1, version_no=1, created_by=1),
                AssetVersion(id=2, asset_id=2, version_no=1, parent_id=1, created_by=1),
            ])
            db.commit()

            _detach_asset_versions(db, [1])
            db.query(AssetVersion).filter(AssetVersion.asset_id == 1).delete(synchronize_session=False)
            db.commit()

            self.assertIsNone(db.get(AssetVersion, 2).parent_id)
            self.assertIsNone(db.get(AssetVersion, 1))
        finally:
            db.close()
            Base.metadata.drop_all(engine, tables=tables)
            engine.dispose()

    def test_model_specific_prices_override_provider_estimates(self):
        engine = create_engine("sqlite://")
        tables = [User.__table__, ModelProvider.__table__, ModelConfig.__table__, UsageLog.__table__]
        Base.metadata.create_all(engine, tables=tables)

        @event.listens_for(UsageLog, "before_insert")
        def assign_sqlite_id(_mapper, connection, row):
            if connection.dialect.name == "sqlite" and row.id is None:
                row.id = (connection.execute(UsageLog.__table__.select().with_only_columns(UsageLog.id)).scalar() or 0) + 1

        db = Session(engine)
        try:
            provider = ModelProvider(
                id=1, name="Test", platform="seedance", base_url="https://example.test",
                capabilities=["video"], cost_hint={"video": {"per_sec": 0.9}},
            )
            db.add(provider)
            db.add(ModelConfig(
                id=1, provider_id=1, scope="global", model_name="seedance-fast",
                capability="video", default_params={"cost_hint": {"per_sec": 0.37}},
            ))
            db.commit()

            usage = gateway.record_usage(
                db, provider, "video", "seedance-fast", project_id=1, user_id=2, generated_sec=10,
            )

            self.assertEqual(float(usage.estimated_cost), 3.7)
            self.assertEqual(float(usage.generated_sec), 10)
        finally:
            db.close()
            event.remove(UsageLog, "before_insert", assign_sqlite_id)
            Base.metadata.drop_all(engine, tables=tables)
            engine.dispose()

    def test_image_usage_uses_the_selected_models_per_image_price(self):
        engine = create_engine("sqlite://")
        tables = [ModelProvider.__table__, ModelConfig.__table__, UsageLog.__table__]
        Base.metadata.create_all(engine, tables=tables)

        @event.listens_for(UsageLog, "before_insert")
        def assign_sqlite_id(_mapper, connection, row):
            if connection.dialect.name == "sqlite" and row.id is None:
                row.id = (connection.execute(UsageLog.__table__.select().with_only_columns(UsageLog.id)).scalar() or 0) + 1

        db = Session(engine)
        try:
            provider = ModelProvider(
                id=1, name="Test", platform="seedance", base_url="https://example.test",
                capabilities=["image"], cost_hint={"image": {"per_image": 0.8}},
            )
            db.add(provider)
            db.add(ModelConfig(
                id=1, provider_id=1, scope="global", model_name="seedance-image",
                capability="image", default_params={"cost_hint": {"per_image": 0.23}},
            ))
            db.commit()

            usage = gateway.record_usage(db, provider, "image", "seedance-image", project_id=1, user_id=2)

            self.assertEqual(float(usage.estimated_cost), 0.23)
            self.assertEqual(usage.capability, "image")
        finally:
            db.close()
            event.remove(UsageLog, "before_insert", assign_sqlite_id)
            Base.metadata.drop_all(engine, tables=tables)
            engine.dispose()

    def test_unregistered_local_video_files_are_exposed_to_media_library(self):
        from app.config import settings
        with tempfile.TemporaryDirectory(prefix="media-library-") as folder:
            previous = settings.STORAGE_DIR
            settings.STORAGE_DIR = Path(folder)
            try:
                project_dir = Path(folder) / "projects" / "7" / "generated" / "video"
                project_dir.mkdir(parents=True)
                (project_dir / "orphan.mp4").write_bytes(b"video")
                (project_dir / "already-listed.mp4").write_bytes(b"video")
                (project_dir / "notes.txt").write_text("ignore")

                items = _project_stored_media(7, {"/files/projects/7/generated/video/already-listed.mp4"})

                self.assertEqual(len(items), 1)
                self.assertEqual(items[0]["media_type"], "video")
                self.assertEqual(items[0]["stored_path"], "generated/video/orphan.mp4")
            finally:
                settings.STORAGE_DIR = previous


if __name__ == "__main__":
    unittest.main()
