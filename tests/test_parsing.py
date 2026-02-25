import unittest

from app import extract_asin, parse_input_lines


class ParsingTests(unittest.TestCase):
    def test_extract_asin_from_link(self):
        self.assertEqual(extract_asin("https://www.amazon.com/dp/B08N5WRWNW"), "B08N5WRWNW")

    def test_extract_asin_from_raw(self):
        self.assertEqual(extract_asin("b07pgl2zsl"), "B07PGL2ZSL")

    def test_parse_input_lines(self):
        lines = ["B07PGL2ZSL, https://www.amazon.com/dp/B08N5WRWNW", "", "B09TEST123"]
        self.assertEqual(
            parse_input_lines(lines),
            ["B07PGL2ZSL", "https://www.amazon.com/dp/B08N5WRWNW", "B09TEST123"],
        )


if __name__ == "__main__":
    unittest.main()
