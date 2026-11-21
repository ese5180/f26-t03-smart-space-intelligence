"""Mistakes Python lets through without a word. On 11/20 VoiceService had two methods called stop: the second (quiet the
speaker) silently replaced the first (shut the assistant down), so every change of voice, model or port left the old
worker running and the speaker's port held."""
import ast
from pathlib import Path
import unittest

PACKAGE = Path(__file__).resolve().parents[1] / "s2i_hub"


class CodeShape(unittest.TestCase):
    def test_no_class_defines_a_method_twice(self):
        twice = []
        for path in sorted(PACKAGE.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if not isinstance(node, ast.ClassDef):
                    continue
                seen = {}
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        decorated = {getattr(d, "attr", None) for d in item.decorator_list}
                        if decorated & {"setter", "getter", "deleter"}:
                            continue   # a property's setter has the property's name
                        if item.name in seen:
                            twice.append(f"{path.relative_to(PACKAGE)}:{item.lineno} {node.name}.{item.name} "
                                         f"(first at line {seen[item.name]})")
                        seen[item.name] = item.lineno
        self.assertEqual(twice, [])


if __name__ == "__main__":
    unittest.main()
