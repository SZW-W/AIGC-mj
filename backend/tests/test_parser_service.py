import unittest

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.db import Base
from app.models import EntityDraft, Episode, Scene, Script
from app.services.parser_service import parse_script


class ScriptEntityParsingTests(unittest.TestCase):
    def test_json_scenes_map_to_persisted_scene_ids(self):
        engine = create_engine("sqlite://")
        tables = [Script.__table__, Episode.__table__, Scene.__table__, EntityDraft.__table__]
        Base.metadata.create_all(engine, tables=tables)
        next_draft_id = iter(range(100, 200))

        def assign_sqlite_id(_mapper, _connection, draft):
            if draft.id is None:
                draft.id = next(next_draft_id)

        event.listen(EntityDraft, "before_insert", assign_sqlite_id)
        try:
            with Session(engine) as db:
                script = Script(
                    id=8, project_id=12, created_by=1, title="示例剧本", content_json={
                        "episodes": [{
                            "episode_no": 1,
                            "scenes": [{
                                "scene_no": 1,
                                "location": "城郊废弃仓库",
                                "characters": ["风叔"],
                                "props": ["罗盘"],
                                "costumes": ["旧道袍"],
                            }],
                        }],
                    },
                )
                db.add(script)
                db.flush()
                episode = Episode(id=20, script_id=script.id, project_id=12, episode_no=1, title="第一集")
                db.add(episode)
                db.flush()
                db.add(Scene(id=31, episode_id=episode.id, project_id=12, scene_no=1,
                             location="城郊废弃仓库", characters=["风叔"], props=["罗盘"], costumes=["旧道袍"]))
                db.commit()

                drafts = parse_script(db, script)

                self.assertEqual({draft.entity_type for draft in drafts}, {"character", "scene", "prop", "costume"})
                self.assertTrue(all(draft.source_scene_ids == [31] for draft in drafts))
        finally:
            event.remove(EntityDraft, "before_insert", assign_sqlite_id)
            Base.metadata.drop_all(engine, tables=tables)


if __name__ == "__main__":
    unittest.main()
