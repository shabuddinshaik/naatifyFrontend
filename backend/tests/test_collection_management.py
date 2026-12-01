import asyncio
import os
import struct
import tempfile
import unittest
import zlib
from io import BytesIO
from pathlib import Path

os.environ.setdefault("ADMIN_USERNAME", "naatify-test-admin")
os.environ.setdefault("ADMIN_PASSWORD", "naatify-test-password")
os.environ.setdefault("SECRET_KEY", "naatify-tests-only-secret-key")

from app import main


def png_chunk(chunk_type, data):
    return (
        struct.pack(">I", len(data))
        + chunk_type
        + data
        + struct.pack(">I", zlib.crc32(chunk_type + data) & 0xFFFFFFFF)
    )


def one_pixel_png(color):
    return (
        b"\x89PNG\r\n\x1a\n"
        + png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + png_chunk(b"IDAT", zlib.compress(b"\x00" + bytes(color)))
        + png_chunk(b"IEND", b"")
    )


class CollectionManagementTests(unittest.TestCase):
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

    def create_collection(self):
        return main.create_collection(
            main.CollectionRequest(
                title="Original collection",
                author="Original compiler",
                description="Original description",
            ),
            self.admin,
        )

    def create_published_naat(self):
        naat = main.create_naat(
            main.NaatCreateRequest(
                title="Test Naat",
                poet="Test Poet",
                book_name="Test Book",
                page_number=None,
                source_language="Urdu",
                original_text="Original lyrics",
                source_format="urdu_script",
            ),
            self.admin,
        )
        main.save_naat_version(
            naat["id"],
            main.NaatVersionRequest(
                language="Roman Urdu",
                format="transliteration",
                text="Roman lyrics",
                status="approved",
                script_code="ur-Latn",
            ),
            self.admin,
        )
        main.publish_naat(naat["id"], self.admin)
        return naat

    def test_edit_collection_cover_assignment_and_public_response(self):
        collection = self.create_collection()
        naat = self.create_published_naat()

        main.assign_naat_collection(
            naat["id"], main.CollectionAssignmentRequest(collection_id=collection["id"]), self.admin
        )

        updated = main.update_collection(
            collection["id"],
            main.CollectionRequest(
                title="Updated collection",
                author="Updated compiler",
                description="Updated description",
            ),
            self.admin,
        )
        self.assertEqual(updated["id"], collection["id"])
        self.assertEqual(updated["title"], "Updated collection")
        self.assertEqual(updated["author"], "Updated compiler")
        self.assertEqual(updated["description"], "Updated description")

        upload = main.UploadFile(
            file=BytesIO(one_pixel_png((24, 120, 80))),
            filename="replacement.png",
        )
        asyncio.run(main.upload_collection_cover(collection["id"], upload, self.admin))

        public_collection = main.public_get_collection(collection["id"])
        self.assertEqual(public_collection["title"], "Updated collection")
        self.assertEqual(public_collection["author"], "Updated compiler")
        self.assertEqual(public_collection["description"], "Updated description")
        self.assertEqual(public_collection["naat_count"], 1)
        self.assertEqual(public_collection["cover_url"], f"/api/v1/public/collections/{collection['id']}/cover")
        cover_response = main.public_collection_cover(collection["id"])
        self.assertTrue(Path(cover_response.path).is_file())

        main.assign_naat_collection(
            naat["id"], main.CollectionAssignmentRequest(collection_id=None), self.admin
        )
        with main.connect_db() as conn:
            saved_naat = conn.execute("SELECT id, collection_id FROM naats WHERE id = ?", (naat["id"],)).fetchone()
        self.assertIsNotNone(saved_naat)
        self.assertIsNone(saved_naat["collection_id"])
        self.assertNotIn(collection["id"], {item["id"] for item in main.public_list_collections()["collections"]})

        main.assign_naat_collection(
            naat["id"], main.CollectionAssignmentRequest(collection_id=collection["id"]), self.admin
        )
        with main.connect_db() as conn:
            saved_naat = conn.execute("SELECT id, collection_id FROM naats WHERE id = ?", (naat["id"],)).fetchone()
        self.assertEqual(saved_naat["id"], naat["id"])
        self.assertEqual(saved_naat["collection_id"], collection["id"])
        self.assertIn(collection["id"], {item["id"] for item in main.public_list_collections()["collections"]})


if __name__ == "__main__":
    unittest.main()
