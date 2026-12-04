import csv
import io
import tempfile
import unittest

from pathlib import Path

from tools.csv_utils import (
    CSV_FIELD_SIZE_LIMIT,
    dict_reader,
)

from tools.analysis_utils import _read_csv_rows


class TestCSVUtils(unittest.TestCase):

    def setUp(self):
        self.previous_limit = csv.field_size_limit()

    def tearDown(self):
        csv.field_size_limit(self.previous_limit)

    def test_large_description(self):

        csv.field_size_limit(131072)

        description = "x" * 173658

        content = io.StringIO(
            "Project,Package,Smell,Description\n"
            f"test,example,Unstable Dependency,{description}\n"
        )

        rows = list(dict_reader(content))

        self.assertEqual(len(rows), 1)
        self.assertEqual(
            rows[0]["Description"], description
        )

    def test_smell_reader_large_description(self):

        csv.field_size_limit(131072)

        description = "x" * 173658

        with tempfile.TemporaryDirectory() as temp:

            path = Path(temp) / "ArchitectureSmells.csv"

            path.write_text(
                "Project,Package,Smell,Description\n"
                f"test,example,Unstable Dependency,{description}\n",
                encoding="utf-8",
            )

            rows = _read_csv_rows(path)

            self.assertEqual(len(rows), 1)
            self.assertEqual(
                rows[0]["Description"], description
            )

    def test_regular_csv(self):

        content = io.StringIO(
            "Package,Smell\n"
            "example,God Component\n"
        )

        rows = list(dict_reader(content))

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["Package"], "example")
        self.assertEqual(rows[0]["Smell"], "God Component")

    def test_preserve_higher_limit(self):

        higher_limit = CSV_FIELD_SIZE_LIMIT * 2

        csv.field_size_limit(higher_limit)

        list(dict_reader(io.StringIO("A,B\n1,2\n")))

        self.assertEqual(
            csv.field_size_limit(), higher_limit
        )


if __name__ == "__main__":
    unittest.main()
