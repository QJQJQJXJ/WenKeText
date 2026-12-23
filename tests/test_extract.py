"""WenKeText 回归测试：覆盖 Issues #1-#4 的四项修复。

运行：python -m unittest discover -s tests -v
（或 pytest tests/）
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from extract import (
    analyze_text_quality,
    classify_document,
    create_unique_output_dir,
    detect_garbled_ratio,
    pack_sections_into_batches,
)


class TestIssue1ClassifyDocument(unittest.TestCase):
    def test_blank_scanned_garbled_normal(self):
        self.assertEqual(classify_document("", image_count=0), "blank")
        self.assertEqual(classify_document("   \n", image_count=3), "scanned")
        self.assertEqual(classify_document("\ufffd" * 50 + "正文", image_count=0), "garbled")
        self.assertEqual(
            classify_document("这是一段正常的中文正文，用于验证分类。" * 10, image_count=0),
            "normal",
        )


class TestIssue2ControlChars(unittest.TestCase):
    def test_control_chars_counted_but_whitespace_excluded(self):
        text = "正常文本\t带制表符\n带换行\r带回车" + "\x03\x00\x1f"
        stats = analyze_text_quality(text)
        self.assertEqual(stats["control_count"], 3)
        count, ratio = detect_garbled_ratio(text)
        self.assertEqual(count, 3)
        self.assertGreater(ratio, 0)
        # 纯正常文本（含 \t\n\r）不应误报
        self.assertEqual(detect_garbled_ratio("中文正文\t\n\r"), (0, 0.0))


class TestIssue3UniqueOutputDir(unittest.TestCase):
    def test_same_second_no_collision(self):
        with tempfile.TemporaryDirectory() as tmp:
            dirs = [create_unique_output_dir(tmp) for _ in range(20)]
            self.assertEqual(len(set(dirs)), 20)
            self.assertTrue(all(d.is_dir() for d in dirs))
            # 微秒级时间戳：目录名形如 AI阅读包_YYYYMMDD_HHMMSS_ffffff
            self.assertRegex(dirs[0].name, r"^AI阅读包_\d{8}_\d{6}_\d{6}$")


class TestIssue4PackingBudget(unittest.TestCase):
    def test_budget_includes_titles_and_separators_and_splits_long_page(self):
        budget = 1000
        sections = [
            ("D001 《短文》", "甲" * 400),
            ("D002 《超长单页》", "乙" * 2500),  # 单页远超预算，必须切分
            ("D003 《短文二》", "丙" * 400),
        ]
        batches = pack_sections_into_batches(sections, budget=budget)
        self.assertGreater(len(batches), 1)
        for batch in batches:
            self.assertLessEqual(len(batch), budget)
        # 内容无丢失（标题行除外）
        joined = "".join(batches)
        self.assertEqual(joined.count("甲"), 400)
        self.assertEqual(joined.count("乙"), 2500)
        self.assertEqual(joined.count("丙"), 400)


if __name__ == "__main__":
    unittest.main()


class TestHumanReadableCitation(unittest.TestCase):
    def test_human_citation_formats(self):
        from extract import human_citation

        self.assertEqual(
            human_citation("Transculturalism溯源_章晓英", "98", 3, "verified"),
            "（《Transculturalism溯源》，第98页）",
        )
        self.assertIn("推断", human_citation("某论文", "98", 3, "inferred"))
        self.assertIn("PDF第1页", human_citation("某论文", None, 1, "needs_review"))
