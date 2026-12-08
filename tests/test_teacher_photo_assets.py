import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.bot import logic_find


class TeacherPhotoAssetTests(unittest.TestCase):
    def test_exact_existing_jpg_is_used(self):
        with tempfile.TemporaryDirectory() as tmp:
            photo = Path(tmp) / "Иванов Иван Иванович.jpg"
            photo.write_bytes(b"original-jpeg-bytes")
            with patch.dict(os.environ, {"TEACHER_PHOTO_DIR": tmp}):
                self.assertEqual(
                    logic_find._teacher_photo_path("Иванов Иван Иванович"),
                    str(photo),
                )

    def test_missing_photo_is_not_invented(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"TEACHER_PHOTO_DIR": tmp}):
                self.assertIsNone(logic_find._teacher_photo_path("Петров Петр Петрович"))

    def test_filename_cannot_escape_photo_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"TEACHER_PHOTO_DIR": tmp}):
                self.assertIsNone(logic_find._teacher_photo_path("../secret"))

    def test_raw_url_uses_exact_original_filename(self):
        url = logic_find._teacher_photo_url("Иванов Иван Иванович")
        self.assertEqual(
            url,
            "https://raw.githubusercontent.com/dyukk-y/sgugit/main/data/teacher_photos/"
            "%D0%98%D0%B2%D0%B0%D0%BD%D0%BE%D0%B2%20%D0%98%D0%B2%D0%B0%D0%BD%20%D0%98%D0%B2%D0%B0%D0%BD%D0%BE%D0%B2%D0%B8%D1%87.jpg",
        )

    def test_known_missing_portrait_does_not_get_a_url(self):
        self.assertIsNone(logic_find._teacher_photo_url("Боровиков Эдуард Алексеевич"))

    def test_url_rejects_path_traversal(self):
        self.assertIsNone(logic_find._teacher_photo_url("../secret"))

if __name__ == "__main__":
    unittest.main()
