import pathlib
import tempfile
import unittest

from wc_notes import count


class Count(unittest.TestCase):
    def test_counts_only_markdown(self):
        with tempfile.TemporaryDirectory() as d:
            folder = pathlib.Path(d)
            (folder / "a.md").write_text("one two\nthree", encoding="utf-8")
            (folder / "empty.md").write_text("", encoding="utf-8")
            (folder / "b.txt").write_text("ignored", encoding="utf-8")
            self.assertEqual(count(folder), {"a.md": 3, "empty.md": 0})


if __name__ == "__main__":
    unittest.main()
