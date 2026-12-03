"""Offline tests for external-agent plans, budget blocks and the CI helper."""

import contextlib
import io
import json
import re
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mccp import foundry_external, gateway
from mccp.cli import main
from mccp.config import Settings
from mccp.receipts import ReceiptWriter
from mccp.registry import build_inventory

ROOT = Path(__file__).resolve().parents[2]
PUBLIC_ROLE_IDS = {
    "5e0bd9bd-7b93-4f28-af87-19fc36ad61bd",
    "312a565d-c81f-4fd8-895a-4e21e48d571c",
    "73c42c96-874c-492b-b04d-ab87d138a893",
}
GUID = re.compile(r"\b[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}\b")


class ExternalAgentTests(unittest.TestCase):
    def test_candidates_and_request_correlation(self):
        agents, _ = build_inventory(Settings())
        chosen = foundry_external.candidates(agents)
        self.assertEqual(
            {a.agent_id for a in chosen},
            {"contoso-supply-forecast", "contoso-patient-scheduling", "contoso-analytics-sql"},
        )
        request = foundry_external.external_agent_request(chosen[0])
        self.assertEqual(request["call"], "project.agents.create_version")
        self.assertEqual(request["definition"], {
            "type": "ExternalAgentDefinition", "otel_agent_id": chosen[0].agent_id,
        })

    def test_local_and_unauthorized_are_dry_run(self):
        agents, _ = build_inventory(Settings())
        agent = foundry_external.candidates(agents)[0]
        with tempfile.TemporaryDirectory() as directory:
            for settings, authorize in ((Settings(), True), (Settings(mode="azure"), False)):
                receipt = foundry_external.register_external(
                    settings, ReceiptWriter(Path(directory)), agent, authorize=authorize,
                )
                self.assertEqual(receipt.status, "DRY_RUN")
                self.assertIn("metadata only", receipt.detail["note"])
                self.assertEqual(json.loads(Path(receipt.path).read_text())["status"], "DRY_RUN")

    def test_live_authorization_is_not_an_independent_approval(self):
        agents, _ = build_inventory(Settings())
        agent = foundry_external.candidates(agents)[0]
        with tempfile.TemporaryDirectory() as directory:
            writer = ReceiptWriter(Path(directory))
            with self.assertRaisesRegex(RuntimeError, "independent approval"):
                foundry_external.register_external(
                    Settings(mode="azure", foundry_project_endpoint="https://project.example"),
                    writer, agent, authorize=True,
                )
            self.assertEqual(writer.receipts, [])

    def test_foundry_hosted_agent_is_rejected(self):
        agents, _ = build_inventory(Settings())
        agent = next(a for a in agents if a.platform == "foundry")
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(RuntimeError, "not a supported external-agent"):
                foundry_external.register_external(Settings(), ReceiptWriter(Path(directory)), agent)

    def test_cli_json_uses_offline_fixture_even_in_azure_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Settings(mode="azure", artifacts_dir=Path(directory))
            with mock.patch("mccp.cli.Settings.from_env", return_value=settings), \
                 mock.patch("mccp.registry.FoundryAdapter.list_agents") as live, \
                 mock.patch("mccp.registry.BedrockAdapter.list_agents") as aws, \
                 mock.patch("mccp.cli.emit_json") as output:
                status = main(["register-external", "--mode", "azure", "--format", "json"])
            self.assertEqual(status, 0)
            live.assert_not_called()
            aws.assert_not_called()
            receipts = output.call_args.args[0]
            self.assertEqual(len(receipts), 3)
            self.assertTrue(all(r["status"] == "DRY_RUN" for r in receipts))

    def test_cli_refuses_live_write_before_inventory_or_receipts(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Settings(mode="azure", artifacts_dir=Path(directory))
            with mock.patch("mccp.cli.Settings.from_env", return_value=settings), \
                 mock.patch("mccp.cli.build_inventory") as inventory, \
                 contextlib.redirect_stdout(io.StringIO()):
                status = main(["register-external", "--mode", "azure", "--authorize"])
            self.assertEqual(status, 1)
            inventory.assert_not_called()
            self.assertEqual(list(Path(directory).iterdir()), [])


class BudgetBlockTests(unittest.TestCase):
    def test_budget_429_is_not_a_retryable_throttle(self):
        for header in ("x-ms-budget-cause", "X-MS-BUDGET-CAUSE"):
            result = gateway.parse_response(
                429, {header: "budget_exceeded", "Retry-After": "30"},
                {"error": {"code": "budget_exceeded"}}, "a", "u", simulated=False,
            )
            self.assertEqual(result.outcome, "budget_blocked")
            self.assertEqual(result.budget_cause, "budget_exceeded")
            self.assertIsNone(result.retry_after)

    def test_normal_throttle_and_non_429_behavior_are_preserved(self):
        for status, headers, outcome in (
            (429, {"Retry-After": "7"}, "throttled"),
            (503, {"Retry-After": "7", "x-ms-budget-cause": "budget_exceeded"}, "global_kill"),
        ):
            result = gateway.parse_response(status, headers, {}, "a", "u", simulated=True)
            self.assertEqual(result.outcome, outcome)
            self.assertEqual(result.retry_after, 7)

    def test_gateway_does_not_retry_budget_block(self):
        agents, _ = build_inventory(Settings())
        with mock.patch.object(
            gateway, "http_json",
            return_value=(429, {"x-ms-budget-cause": "budget_exceeded", "Retry-After": "30"}, {}),
        ) as http:
            result = gateway.GatewayClient(
                Settings(mode="azure", apim_gateway_url="https://gateway.example"),
            ).chat(agents[0], "synthetic-token", "hello")
        self.assertEqual(result.outcome, "budget_blocked")
        http.assert_called_once()


class BaseRepoCiTests(unittest.TestCase):
    def test_demo_source_has_only_public_role_guids(self):
        for path in ROOT.rglob("*"):
            if not path.is_file() or any(
                part in {"__pycache__", ".venv", "artifacts", ".pytest_cache", ".ruff_cache"}
                for part in path.relative_to(ROOT).parts
            ):
                continue
            if path.suffix not in {".py", ".md", ".json", ".bicep", ".bicepparam", ".ipynb", ".yaml", ".xml", ".sh", ".toml", ".jsonl"}:
                continue
            found = {value.lower() for value in GUID.findall(path.read_text(encoding="utf-8"))}
            self.assertFalse(found - PUBLIC_ROLE_IDS, str(path.relative_to(ROOT)))

    def test_fixture_ids_are_not_guids(self):
        data = json.loads((ROOT / "data/mccp/agents.json").read_text(encoding="utf-8"))
        for agent in data["agents"]:
            self.assertFalse(GUID.fullmatch(agent.get("entra_agent_id", "") or "x"))

    def test_ci_helper_preview_apply_and_repeat_preserve_other_settings(self):
        helper = runpy.run_path(str(ROOT / "tools/patch_base_repo_ci.py"))
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            root = Path(directory)
            (root / "scripts").mkdir()
            pyproject = '[tool.ruff]\nline-length = 100\n[tool.pytest.ini_options]\ntestpaths = ["tests"]\n'
            scanner = (
                'PUBLIC_ROLE_IDS = {\n'
                '        "73c42c96-874c-492b-b04d-ab87d138a893",  # Log Analytics Reader\n'
                '        "5e0bd9bd-7b93-4f28-af87-19fc36ad61bd",  # Cognitive Services OpenAI User\n'
                '}\n'
            )
            py_path, scan_path = root / "pyproject.toml", root / "scripts/scan_public.py"
            py_path.write_text(pyproject, encoding="utf-8")
            scan_path.write_text(scanner, encoding="utf-8")
            self.assertEqual(helper["main"]([], root=root), 0)
            self.assertEqual(py_path.read_text(), pyproject)
            self.assertEqual(scan_path.read_text(), scanner)
            self.assertEqual(helper["main"](["--apply"], root=root), 0)
            updated = (py_path.read_text(), scan_path.read_text())
            self.assertIn('[tool.pytest.ini_options]\ntestpaths = ["tests"]', updated[0])
            self.assertIn('extend-exclude = ["demos/mccp-multicloud-control-plane"]', updated[0])
            for role in PUBLIC_ROLE_IDS:
                self.assertEqual(updated[1].count(role), 1)
            self.assertEqual(helper["main"](["--apply"], root=root), 0)
            self.assertEqual((py_path.read_text(), scan_path.read_text()), updated)

    def test_ci_helper_conflict_does_not_partially_write(self):
        helper = runpy.run_path(str(ROOT / "tools/patch_base_repo_ci.py"))
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stderr(io.StringIO()):
            root = Path(directory)
            (root / "scripts").mkdir()
            py_path, scan_path = root / "pyproject.toml", root / "scripts/scan_public.py"
            original = '[tool.ruff]\nline-length = 100\n'
            py_path.write_text(original, encoding="utf-8")
            scan_path.write_text("changed scanner without the expected anchor\n", encoding="utf-8")
            with self.assertRaises(SystemExit):
                helper["main"](["--apply"], root=root)
            self.assertEqual(py_path.read_text(), original)


if __name__ == "__main__":
    unittest.main()
