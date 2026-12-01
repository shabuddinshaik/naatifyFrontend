import asyncio
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("ADMIN_USERNAME", "naatify-test-admin")
os.environ.setdefault("ADMIN_PASSWORD", "naatify-test-password")
os.environ.setdefault("SECRET_KEY", "naatify-tests-only-secret-key")

from app import main


class ContentEventsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_db_path = main.DB_PATH
        self.original_upload_dir = main.UPLOAD_DIR
        self.original_cover_dir = main.COVER_DIR
        main.DB_PATH = Path(self.temp_dir.name) / "naatify-test.db"
        main.UPLOAD_DIR = Path(self.temp_dir.name) / "uploads"
        main.COVER_DIR = main.UPLOAD_DIR / "covers"
        main.initialize_db()
        self.admin = {"username": "naatify-test-admin"}

    def tearDown(self):
        main.DB_PATH = self.original_db_path
        main.UPLOAD_DIR = self.original_upload_dir
        main.COVER_DIR = self.original_cover_dir
        try:
            self.temp_dir.cleanup()
        except Exception:
            pass

    def test_draft_operations_emit_no_events(self):
        dua = main.create_dua(
            main.DuaRequest(
                title="Draft Dua",
                arabic_text="سُبْحَانَ اللَّهِ",
                category="General",
                status="draft",
            ),
            self.admin,
        )
        events = main.public_get_events(since_id=0)["events"]
        self.assertEqual(len(events), 0)

    def test_publish_dua_emits_published_event(self):
        dua = main.create_dua(
            main.DuaRequest(
                title="Draft Dua",
                arabic_text="سُبْحَانَ اللَّهِ",
                category="General",
                status="draft",
            ),
            self.admin,
        )
        main.publish_dua(dua["id"], self.admin)

        events = main.public_get_events(since_id=0)["events"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["entity_type"], "dua")
        self.assertEqual(events[0]["entity_id"], dua["id"])
        self.assertEqual(events[0]["action"], "published")

    def test_update_published_dua_emits_updated_event(self):
        dua = main.create_dua(
            main.DuaRequest(
                title="Published Dua",
                arabic_text="سُبْحَانَ اللَّهِ",
                category="General",
                status="published",
            ),
            self.admin,
        )
        main.update_dua(
            dua["id"],
            main.DuaRequest(
                title="Updated Title",
                arabic_text="سُبْحَانَ اللَّهِ العَظِيمِ",
                category="General",
                status="published",
            ),
            self.admin,
        )

        events = main.public_get_events(since_id=0)["events"]
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0]["action"], "published")
        self.assertEqual(events[1]["action"], "updated")

    def test_unpublish_and_delete_published_dua_emits_events(self):
        dua = main.create_dua(
            main.DuaRequest(
                title="Published Dua",
                arabic_text="سُبْحَانَ اللَّهِ",
                category="General",
                status="published",
            ),
            self.admin,
        )
        main.unpublish_dua(dua["id"], self.admin)
        main.publish_dua(dua["id"], self.admin)
        main.delete_dua(dua["id"], self.admin)

        events = main.public_get_events(since_id=0)["events"]
        actions = [ev["action"] for ev in events]
        self.assertEqual(actions, ["published", "unpublished", "published", "deleted"])

    def test_failed_operation_emits_no_event(self):
        initial_events = main.public_get_events(since_id=0)["events"]
        with self.assertRaises(main.HTTPException):
            main.publish_dua("nonexistent_dua_id", self.admin)

        after_events = main.public_get_events(since_id=0)["events"]
        self.assertEqual(len(initial_events), len(after_events))

    def test_catchup_events_query(self):
        d1 = main.create_dua(main.DuaRequest(title="D1", arabic_text="A1", category="C", status="published"), self.admin)
        d2 = main.create_dua(main.DuaRequest(title="D2", arabic_text="A2", category="C", status="published"), self.admin)

        all_events = main.public_get_events(since_id=0)["events"]
        self.assertEqual(len(all_events), 2)

        first_id = all_events[0]["id"]
        catchup = main.public_get_events(since_id=first_id)["events"]
        self.assertEqual(len(catchup), 1)
        self.assertEqual(catchup[0]["entity_id"], d2["id"])

    def test_broadcaster_fanout_to_subscribers(self):
        q1 = main.broadcaster.subscribe()
        q2 = main.broadcaster.subscribe()

        event_data = {"id": 1, "entity_type": "dua", "entity_id": "d1", "action": "published", "timestamp": "2025-01-01T00:00:00Z"}
        main.broadcaster.publish(event_data)

        self.assertFalse(q1.empty())
        self.assertFalse(q2.empty())

        rec1 = q1.get_nowait()
        rec2 = q2.get_nowait()
        self.assertEqual(rec1["entity_id"], "d1")
        self.assertEqual(rec2["entity_id"], "d1")

        main.broadcaster.unsubscribe(q1)
        main.broadcaster.unsubscribe(q2)


if __name__ == "__main__":
    unittest.main()
