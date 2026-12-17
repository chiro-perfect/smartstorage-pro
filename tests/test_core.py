import tempfile
import unittest
from pathlib import Path

from nettoyeur_pc import (
    build_sort_plan,
    execute_sort_plan,
    resolve_assistant_intent,
    undo_sort_records,
)


class AssistantIntentTests(unittest.TestCase):
    def test_accents_and_duplicates_take_priority_over_disk_word(self):
        self.assertEqual(
            resolve_assistant_intent("Rechercher les doublons sur mon disque"),
            "duplicates",
        )

    def test_common_local_commands(self):
        cases = {
            "État de mes disques": "storage",
            "Organiser mes fichiers": "sort",
            "aide": "help",
            "J’aimerais une recette": "unknown",
        }
        for command, expected in cases.items():
            with self.subTest(command=command):
                self.assertEqual(resolve_assistant_intent(command), expected)


class FileSortingTests(unittest.TestCase):
    def test_plan_is_preview_only_and_avoids_overwrite(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            source = root / "rapport.pdf"
            existing = root / "Documents" / "rapport.pdf"
            source.write_text("source", encoding="utf-8")
            existing.parent.mkdir()
            existing.write_text("existing", encoding="utf-8")

            plan = build_sort_plan(root)

            self.assertTrue(source.exists())
            self.assertEqual(plan[0][1].name, "rapport (2).pdf")
            self.assertEqual(existing.read_text(encoding="utf-8"), "existing")

    def test_sort_can_be_undone_without_overwriting(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            original = root / "notes.txt"
            original.write_text("keep this", encoding="utf-8")

            moved, errors = execute_sort_plan(root, build_sort_plan(root))
            self.assertEqual(errors, [])
            self.assertFalse(original.exists())
            self.assertEqual((root / "Documents" / "notes.txt").read_text(encoding="utf-8"), "keep this")

            restored, errors = undo_sort_records(root, moved)
            self.assertEqual(errors, [])
            self.assertEqual(restored, 1)
            self.assertEqual(original.read_text(encoding="utf-8"), "keep this")


if __name__ == "__main__":
    unittest.main()
