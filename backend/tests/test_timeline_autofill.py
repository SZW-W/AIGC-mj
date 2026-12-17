import unittest

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.db import Base
from app.models import (
    Clip,
    Project,
    Shot,
    Timeline,
    TimelineClip,
    TimelineTrack,
    User,
)
from app.routers.timeline import auto_fill_timeline


class TimelineAutoFillTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        self.tables = [
            User.__table__, Project.__table__, Timeline.__table__, TimelineTrack.__table__,
            TimelineClip.__table__, Shot.__table__, Clip.__table__,
        ]
        Base.metadata.create_all(self.engine, tables=self.tables)
        self.next_timeline_clip_id = 1

        def assign_sqlite_id(_mapper, _connection, clip):
            if clip.id is None:
                self.next_timeline_clip_id += 1
                clip.id = self.next_timeline_clip_id

        self.assign_sqlite_id = assign_sqlite_id
        event.listen(TimelineClip, "before_insert", self.assign_sqlite_id)
        self.db = Session(self.engine)
        self.user = User(id=1, email="editor@example.test", password_hash="x", role="admin", status=1)
        self.project = Project(id=1, owner_id=1, name="Test", status="active")
        self.db.add_all([self.user, self.project])
        self.db.flush()
        self.timeline = Timeline(id=1, project_id=1, name="Main", version=1, created_by=1)
        self.video_track = TimelineTrack(id=1, timeline_id=1, type="video", track_no=1, name="Video")
        self.db.add_all([self.timeline, self.video_track])
        self.db.flush()

        self.shot = Shot(
            id=1,
            storyboard_id=1,
            project_id=1,
            episode_id=1,
            scene_id=1,
            shot_no=1,
            duration_sec=3,
            dialogue="台词",
        )
        self.image = Clip(
            id=1,
            project_id=1,
            job_id=1,
            shot_id=1,
            media_url="/files/storyboard.png",
            media_type="image",
            duration_sec=3,
            version=1,
        )
        self.db.add_all([self.shot, self.image])
        self.db.flush()

    def tearDown(self):
        event.remove(TimelineClip, "before_insert", self.assign_sqlite_id)
        self.db.close()
        Base.metadata.drop_all(self.engine, tables=self.tables)
        self.engine.dispose()

    def test_autofill_prefers_video_and_keeps_it_on_repeated_runs(self):
        self.db.add(
            TimelineClip(
                id=1,
                timeline_id=1,
                track_id=1,
                asset_url="/files/generated/shot-1.mp4",
                start_ms=0,
                duration_ms=3000,
                # Older timeline rows may lack a generated_by marker. Video type
                # plus shot association must still be enough to retain the clip.
                params={"shot_id": 1, "media_type": "video"},
            )
        )
        self.db.commit()

        for _ in range(2):
            auto_fill_timeline(self.db, self.project, self.timeline)
            clip = self.db.query(TimelineClip).filter(TimelineClip.track_id == 1).one()
            self.assertEqual(clip.asset_url, "/files/generated/shot-1.mp4")
            self.assertEqual(clip.params["media_type"], "video")
            self.assertEqual(clip.params["generated_by"], "auto-fill-video")

    def test_autofill_does_not_put_storyboard_still_images_on_video_track(self):
        auto_fill_timeline(self.db, self.project, self.timeline)
        clips = self.db.query(TimelineClip).filter(TimelineClip.track_id == 1).all()
        self.assertEqual(clips, [])


if __name__ == "__main__":
    unittest.main()
