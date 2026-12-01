import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("ADMIN_USERNAME", "naatify-test-admin")
os.environ.setdefault("ADMIN_PASSWORD", "naatify-test-password")
os.environ.setdefault("SECRET_KEY", "naatify-tests-only-secret-key")

from app import main


class PublishedNaatEditTests(unittest.TestCase):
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

    def create_naat(self, title="Test Naat"):
        return main.create_naat(
            main.NaatCreateRequest(
                title=title,
                poet="Test Poet",
                book_name="Test Book",
                page_number=None,
                source_language="Urdu",
                original_text="Original Urdu lyrics",
                source_format="urdu_script",
            ),
            self.admin,
        )

    def save_version(self, naat_id, text, status="approved"):
        return main.save_naat_version(
            naat_id,
            main.NaatVersionRequest(
                language="Roman Urdu",
                format="transliteration",
                text=text,
                status=status,
                script_code="ur-Latn",
            ),
            self.admin,
        )

    def test_published_naat_metadata_and_version_edits_stay_public_and_revisioned(self):
        naat = self.create_naat()
        draft_saved = main.update_naat(
            naat["id"],
            main.NaatUpdateRequest(
                title="Saved draft title",
                poet="Test Poet",
                book_name="Test Book",
                page_number=naat["page_number"],
                source_language="Urdu",
                original_text="Original Urdu lyrics",
                source_format="urdu_script",
            ),
            self.admin,
        )
        self.assertEqual(draft_saved["status"], "draft")
        self.save_version(naat["id"], "Original roman lyrics")
        main.publish_naat(naat["id"], self.admin)

        updated = main.update_naat(
            naat["id"],
            main.NaatUpdateRequest(
                title="Updated Naat title",
                poet="Test Poet",
                book_name="Test Book",
                page_number=1,
                source_language="Urdu",
                original_text="Updated Urdu lyrics",
                source_format="urdu_script",
            ),
            self.admin,
        )
        self.assertEqual(updated["status"], "published")

        saved_version = self.save_version(
            naat["id"], "Updated roman lyrics", status="draft"
        )
        self.assertEqual(saved_version["status"], "published")

        public_naat = main.public_get_naat(naat["id"])
        self.assertEqual(public_naat["title"], "Updated Naat title")
        self.assertEqual(public_naat["versions"][0]["text"], "Updated roman lyrics")

        with main.connect_db() as conn:
            revision_count = conn.execute(
                "SELECT COUNT(*) FROM naat_revisions WHERE naat_id = ?",
                (naat["id"],),
            ).fetchone()[0]
        self.assertEqual(revision_count, 2)

    def test_published_source_edit_stays_public_and_creates_revision(self):
        naat = self.create_naat()
        with main.connect_db() as conn:
            source_id = conn.execute(
                "SELECT id FROM naat_sources WHERE naat_id = ?",
                (naat["id"],),
            ).fetchone()["id"]
            conn.execute(
                "UPDATE naat_sources SET status = 'approved' WHERE id = ?",
                (source_id,),
            )
        main.publish_naat_source(naat["id"], source_id, self.admin)

        updated_source = main.update_naat_source(
            naat["id"],
            source_id,
            main.NaatSourceRequest(
                language="Urdu",
                script_code="ur-Arab",
                source_format="urdu_script",
                text="Revised Urdu lyrics",
                status="draft",
            ),
            self.admin,
        )
        self.assertEqual(updated_source["status"], "published")
        public_naat = main.public_get_naat(naat["id"])
        self.assertEqual(public_naat["sources"][0]["text"], "Revised Urdu lyrics")

        with main.connect_db() as conn:
            revision = conn.execute(
                "SELECT content FROM naat_revisions WHERE naat_id = ? AND source_id = ?",
                (naat["id"], source_id),
            ).fetchone()
        self.assertEqual(revision["content"], "Original Urdu lyrics")

    def test_publish_rejects_missing_empty_and_unapproved_versions(self):
        missing = self.create_naat("Missing version")
        with self.assertRaises(main.HTTPException) as missing_error:
            main.publish_naat(missing["id"], self.admin)
        self.assertEqual(missing_error.exception.status_code, 422)

        unapproved = self.create_naat("Unapproved version")
        self.save_version(unapproved["id"], "Unreviewed roman text", status="draft")
        with self.assertRaises(main.HTTPException) as unapproved_error:
            main.publish_naat(unapproved["id"], self.admin)
        self.assertEqual(unapproved_error.exception.status_code, 422)

        empty = self.create_naat("Empty version")
        self.save_version(empty["id"], "", status="approved")
        with self.assertRaises(main.HTTPException) as empty_error:
            main.publish_naat(empty["id"], self.admin)
        self.assertEqual(empty_error.exception.status_code, 422)

        incomplete = self.create_naat("Incomplete version")
        self.save_version(incomplete["id"], "ok", status="approved")
        with self.assertRaises(main.HTTPException) as incomplete_error:
            main.publish_naat(incomplete["id"], self.admin)
        self.assertEqual(incomplete_error.exception.status_code, 422)

    def test_published_version_cannot_be_edited_to_empty(self):
        naat = self.create_naat()
        self.save_version(naat["id"], "Approved roman text")
        main.publish_naat(naat["id"], self.admin)
        with self.assertRaises(main.HTTPException) as error:
            self.save_version(naat["id"], "", status="draft")
        self.assertEqual(error.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
