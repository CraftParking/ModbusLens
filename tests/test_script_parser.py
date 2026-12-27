import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "gui"), os.path.join(_ROOT, "gui", "widgets")]

from widgets.script_widget import ScriptError, ScriptRunner, parse_script


class ScriptConditionParserTests(unittest.TestCase):
    def test_operators_inside_quoted_strings_are_not_condition_splits(self):
        sources = [
            'ASSERT "a>b" == "a>b"',
            'IF "x>=y" == "x>=y" THEN LOG "ok"',
            'REPEAT UNTIL "a<b" == "a<b"\nEND',
            'ASSERT "a==b" == "a==b"',
            r'ASSERT "a\">b" == "a\">b"',
        ]
        for source in sources:
            with self.subTest(source=source):
                self.assertTrue(parse_script(source))

    def test_operators_inside_device_references_are_not_condition_splits(self):
        self.assertTrue(parse_script("ASSERT [METER>2].TAG == 1"))
        self.assertTrue(parse_script("ASSERT [METER==2].TAG != 0"))

    def test_string_assertion_evaluates(self):
        results = []
        runner = ScriptRunner(
            modbus_getter=lambda: None,
            server_getter=lambda: None,
            target_mode="client",
            log_callback=lambda message: None,
            result_callback=lambda status, text, detail: results.append((status, text, detail)),
        )
        runner.load(parse_script('ASSERT "a>b" == "a>b"'))
        runner.step()
        self.assertTrue(runner.finished())
        self.assertEqual([result[0] for result in results], ["PASS"])

    def test_operator_only_inside_a_string_is_still_a_missing_comparator(self):
        with self.assertRaisesRegex(ScriptError, "missing comparison operator"):
            parse_script('ASSERT "a>b"')


if __name__ == "__main__":
    unittest.main()
