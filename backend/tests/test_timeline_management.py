import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.models import Clip, ExportPackage, Project, Timeline, TimelineClip, TimelineTrack, User
from app.routers.timeline import BulkMediaDelete, bulk_delete_media, delete_timeline_media, delete_timeline_version, list_timeline_media


class TimelineManagementTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        self.tables = [User.__table__, Project.__table__, Timeline.__table__, TimelineTrack.__table__, TimelineClip.__table__, ExportPackage.__table__, Clip.__table__]
        Base.metadata.create_all(self.engine, tables=self.tables)
        self.db = Session(self.engine)
        self.user = User(id=1, email="editor@example.test", password_hash="x", role="admin", status=1)
        self.project = Project(id=1, owner_id=1, name="Test", status="active")
        self.db.add_all([self.user, self.project])
        self.db.flush()
        self.timeline1 = Timeline(id=1, project_id=1, name="Main", version=1, created_by=1)
        self.timeline2 = Timeline(id=2, project_id=1, name="Main", version=2, created_by=1)
        self.db.add_all([self.timeline1, self.timeline2])
        self.db.flush()

    def tearDown(self):
        self.db.close()
        Base.metadata.drop_all(self.engine, tables=self.tables)
        self.engine.dispose()

    def test_delete_timeline_version_removes_its_tracks_and_clips(self):
        track = TimelineTrack(id=1, timeline_id=1, type="video", track_no=1, name="Video")
        self.db.add(track)
        self.db.flush()
        self.db.add(TimelineClip(id=1, timeline_id=1, track_id=1, asset_url="/files/a.mp4"))
        self.db.commit()

        result = delete_timeline_version(1, self.db, self.user)

        self.assertEqual(result["deleted_id"], 1)
        self.assertIsNone(self.db.get(Timeline, 1))
        self.assertIsNone(self.db.get(TimelineTrack, 1))
        self.assertIsNone(self.db.get(TimelineClip, 1))
        self.assertIsNotNone(self.db.get(Timeline, 2))

    def test_cannot_delete_the_last_timeline_version(self):
        self.db.delete(self.timeline2)
        self.db.commit()

        with self.assertRaises(HTTPException) as caught:
            delete_timeline_version(1, self.db, self.user)

        self.assertEqual(caught.exception.status_code, 409)
        self.assertIsNotNone(self.db.get(Timeline, 1))

    def test_delete_media_removes_shared_asset_references_across_versions(self):
        track = TimelineTrack(id=1, timeline_id=1, type="video", track_no=1, name="Video")
        other_track = TimelineTrack(id=2, timeline_id=2, type="video", track_no=1, name="Video")
        self.db.add_all([track, other_track])
        self.db.flush()
        first = TimelineClip(id=1, timeline_id=1, track_id=1, asset_url="/files/a.mp4")
        second = TimelineClip(id=2, timeline_id=2, track_id=2, asset_url="/files/a.mp4")
        other = TimelineClip(id=3, timeline_id=2, track_id=2, asset_url="/files/b.mp4")
        self.db.add_all([first, second, other])
        self.db.commit()

        delete_timeline_media(1, 1, self.db, self.user)

        self.assertIsNone(self.db.get(TimelineClip, 1))
        self.assertIsNone(self.db.get(TimelineClip, 2))
        self.assertIsNotNone(self.db.get(TimelineClip, 3))

    def test_completed_mp4_export_is_in_editor_media_library(self):
        self.db.add(ExportPackage(
            id=1, project_id=1, timeline_id=1, type="mp4", status="SUCCEEDED",
            file_url="/files/projects/1/export/merged.mp4", message="合成完成",
        ))
        self.db.add(ExportPackage(
            id=2, project_id=1, timeline_id=1, type="mp4", status="RUNNING",
            file_url=None,
        ))
        self.db.commit()

        media = list_timeline_media(1, self.db, self.user)

        self.assertEqual(len(media["exported_media"]), 1)
        self.assertEqual(media["exported_media"][0]["media_url"], "/files/projects/1/export/merged.mp4")
        self.assertTrue(media["exported_media"][0]["is_merged_video"])

    def test_bulk_delete_removes_selected_media_references_across_versions(self):
        first_track = TimelineTrack(id=1, timeline_id=1, type="video", track_no=1, name="Video")
        second_track = TimelineTrack(id=2, timeline_id=2, type="video", track_no=1, name="Video")
        self.db.add_all([first_track, second_track])
        self.db.flush()
        first = TimelineClip(id=1, timeline_id=1, track_id=1, asset_url="/files/shared.mp4")
        second = TimelineClip(id=2, timeline_id=2, track_id=2, asset_url="/files/shared.mp4")
        other = TimelineClip(id=3, timeline_id=2, track_id=2, asset_url="/files/keep.mp4")
        self.db.add_all([first, second, other])
        self.db.commit()

        result = bulk_delete_media(1, BulkMediaDelete(clip_ids=[], timeline_media_ids=[1]), self.db, self.user)

        self.assertEqual(result["deleted_timeline_media"], 1)
        self.assertIsNone(self.db.get(TimelineClip, 1))
        self.assertIsNone(self.db.get(TimelineClip, 2))
        self.assertIsNotNone(self.db.get(TimelineClip, 3))

    def test_bulk_delete_removes_orphaned_local_media_file_and_timeline_refs(self):
        from app.config import settings

        track = TimelineTrack(id=1, timeline_id=1, type="video", track_no=1, name="Video")
        self.db.add(track)
        self.db.flush()
        url = "/files/projects/1/generated/video/orphan.mp4"
        self.db.add(TimelineClip(id=1, timeline_id=1, track_id=1, asset_url=url))
        self.db.commit()

        with tempfile.TemporaryDirectory(prefix="delete-media-") as folder:
            previous = settings.STORAGE_DIR
            settings.STORAGE_DIR = Path(folder)
            try:
                media_file = Path(folder) / "projects" / "1" / "generated" / "video" / "orphan.mp4"
                media_file.parent.mkdir(parents=True)
                media_file.write_bytes(b"mp4")
                result = bulk_delete_media(
                    1, BulkMediaDelete(stored_paths=["generated/video/orphan.mp4"]), self.db, self.user
                )
                self.assertEqual(result["deleted_stored_files"], 1)
                self.assertFalse(media_file.exists())
                self.assertIsNone(self.db.get(TimelineClip, 1))
            finally:
                settings.STORAGE_DIR = previous


if __name__ == "__main__":
    unittest.main()
