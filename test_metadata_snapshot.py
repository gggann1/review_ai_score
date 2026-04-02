import asyncio
import json
import sys
import types
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch


sys.modules.setdefault("openai", types.SimpleNamespace(OpenAI=lambda *args, **kwargs: object()))
sys.modules.setdefault("dotenv", types.SimpleNamespace(load_dotenv=lambda *args, **kwargs: None))

PROJECT_DIR = Path(__file__).resolve().parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import importlib

import video_utils
import main as main_module


class LoadLocalMetadataTests(unittest.IsolatedAsyncioTestCase):
    async def test_load_local_metadata_returns_none_for_not_found(self):
        class FakeResponse:
            status = 404

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

        class FakeSession:
            def get(self, url, timeout=None):
                return FakeResponse()

        result = await video_utils.load_local_metadata(FakeSession(), "257426232")
        self.assertIsNone(result)


class ProcessOneReviewSnapshotPreferenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_process_one_review_prefers_local_snapshot_metadata(self):
        sem = asyncio.Semaphore(1)
        row_data = (0, "rev-1", "https://www.11st.co.kr/products/admin/reviews/detail?contNo=257426232", "", "뷰티", 0, "member-1")
        zero_rules = {}

        local_meta = {
            "product": {
                "name": "로컬 상품",
                "option": "로컬 옵션",
                "image_local_url": "http://10.240.129.13/review/257426232/product_image.jpg",
            },
            "review": {"text": "로컬 리뷰"},
            "video": {"local_url": "http://10.240.129.13/review/257426232/257426232.mp4"},
        }

        with patch.object(main_module, "load_local_metadata", new=AsyncMock(return_value=local_meta), create=True), \
             patch.object(main_module, "fetch_review_metadata", new=AsyncMock(side_effect=AssertionError("fallback should not be used"))), \
             patch.object(main_module, "get_image_b64", new=AsyncMock(return_value="b64")), \
             patch.object(main_module, "download_video_direct", new=AsyncMock(return_value=False)):
            result = await main_module.process_one_review(sem, object(), row_data, zero_rules)

        self.assertEqual(result["opt_name"], "로컬 옵션")
        self.assertEqual(result["review_text"], "로컬 리뷰")
        self.assertEqual(result["reason"], "유효한 링크 없음")


class SnapshotCompletenessTests(unittest.TestCase):
    def test_snapshot_missing_metadata_is_not_complete(self):
        with patch("glob.glob", return_value=[str(PROJECT_DIR / "리뷰동영상_dummy.xlsx")]), \
             patch("os.path.getmtime", return_value=0):
            downloader = importlib.import_module("process_excel_videos")

        with TemporaryDirectory() as tmpdir:
            cont_no = "257426232"
            folder = Path(tmpdir) / cont_no
            folder.mkdir()
            (folder / f"{cont_no}.mp4").write_bytes(b"video")
            (folder / "product_image.jpg").write_bytes(b"image")

            self.assertFalse(downloader.is_snapshot_complete(str(folder), cont_no))


if __name__ == "__main__":
    unittest.main()
