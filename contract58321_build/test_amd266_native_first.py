from pathlib import Path
import unittest

ROOT = Path(__file__).parent.parent
QUEUE = ROOT / ".github" / "workflows" / "contract58321-issue-queue.yml"
HANDOFF = ROOT / ".github" / "workflows" / "contract58321-render-handoff.yml"


class AMD266NativeFirstWorkflowTests(unittest.TestCase):
    def test_issue_queue_is_no_secret_and_render_independent(self):
        text = QUEUE.read_text(encoding="utf-8")
        self.assertIn("issues:", text)
        self.assertIn("types: [opened]", text)
        self.assertIn("contract58321_amd257_pipeline.py", text)
        self.assertIn("--provider openligadb", text)
        self.assertNotIn("CONTRACT58321_MCP_BEARER_TOKEN", text)
        self.assertNotIn("onrender.com", text)
        self.assertIn("actions/upload-artifact@v4", text)

    def test_render_handoff_runs_native_before_optional_render(self):
        text = HANDOFF.read_text(encoding="utf-8")
        native = text.index("Execute native OpenLigaDB-backed Run1")
        render = text.index("Optional Render comparison")
        self.assertLess(native, render)
        self.assertIn("continue-on-error: true", text[render:])
        self.assertIn("SKIPPED_NO_VALID_RENDER_SECRET", text)
        self.assertIn("contract58321-native-result.json", text)

    def test_native_execution_is_not_guarded_by_render_health_or_secret(self):
        text = HANDOFF.read_text(encoding="utf-8")
        native_block = text.split("Execute native OpenLigaDB-backed Run1", 1)[1].split(
            "Optional Render comparison", 1
        )[0]
        self.assertNotIn("RENDER_TOKEN", native_block)
        self.assertNotIn("onrender.com", native_block)
        self.assertNotIn("health", native_block.lower())


if __name__ == "__main__":
    unittest.main()
