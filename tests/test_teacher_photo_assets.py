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


if __name__ == "__main__":
    unittest.main()
