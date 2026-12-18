"""The add-on is a self-contained folder: demos/mccp-multicloud-control-plane in the base repo."""

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mccp import config
from mccp.cli import build_parser
from mccp.config import Settings
from mccp.finops import budget_status

ROOT = Path(__file__).resolve().parents[2]


class DemoFolderLayoutTest(unittest.TestCase):
    def test_standalone_project_files(self):
        for name in ("README.md", "pyproject.toml", "Makefile", ".gitignore", ".env.example"):
            self.assertTrue((ROOT / name).is_file(), name)
        for old in ("MERGE.md", "Makefile.mccp", "pyproject.mccp.toml", ".env.example.mccp"):
            self.assertFalse((ROOT / old).exists(), old)
        py = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('pythonpath = ["src"]', py)
        self.assertIn('packages = ["src/mccp"]', py)

    def test_readme_does_not_extract_over_the_clone(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        commands = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
        self.assertNotIn("unzip -o", commands)
        self.assertNotIn("apply_update.py", commands)
        self.assertNotIn("git checkout -b", commands)
        self.assertNotIn("/tmp", commands)

    def test_nothing_written_outside_the_demo_folder(self):
        sh = (ROOT / "infra/mccp/deploy.sh").read_text(encoding="utf-8")
        self.assertNotIn("/tmp", sh)
        self.assertIn('ROOT="$(cd "$HERE/../.." && pwd)"', sh)
        self.assertIn('ENVF="$ROOT/.env.mccp.azure"', sh)
        self.assertIn('SMOKE="$OUTDIR/smoke-response.json"', sh)
        ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").split()
        for entry in (".env", ".env.mccp.azure", "artifacts/", ".venv/"):
            self.assertIn(entry, ignored)

    def test_settings_paths_resolve_to_demo_folder_from_any_cwd(self):
        code = "from mccp.config import Settings, REPO_ROOT; s=Settings.from_env(); print(REPO_ROOT); print(s.data_dir); print(s.artifacts_dir)"
        env = {k: v for k, v in os.environ.items() if not k.startswith("MCCP_")}
        env["PYTHONPATH"] = str(ROOT / "src")
        with tempfile.TemporaryDirectory() as elsewhere:
            out = subprocess.run([sys.executable, "-c", code], cwd=elsewhere, env=env, capture_output=True, text=True, check=True).stdout.split("\n")
        self.assertEqual(Path(out[0]), ROOT)
        self.assertEqual(Path(out[1]), ROOT / "data" / "mccp")
        self.assertEqual(Path(out[2]), ROOT / "artifacts" / "mccp")

    def test_env_price_table_path_is_independent_of_notebook_cwd(self):
        code = "from mccp.config import Settings; print(Settings.from_env(dotenv=False).price_table_path)"
        for configured in ("data/mccp/prices.json", str(ROOT / "data/mccp/prices.json")):
            with self.subTest(configured=configured), tempfile.TemporaryDirectory() as elsewhere:
                env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "MCCP_PRICE_TABLE": configured}
                result = subprocess.run([sys.executable, "-c", code], cwd=elsewhere, env=env,
                                        capture_output=True, text=True, check=True)
                self.assertEqual(Path(result.stdout.strip()), ROOT / "data/mccp/prices.json")

    def test_environment_overrides_are_typed_and_used_by_cli_and_thresholds(self):
        with patch.dict(os.environ, {
            "MCCP_MAX_TOKENS": "73", "MCCP_WARN_PCT": "65",
            "MCCP_CALL_PROMPT": "Configured prompt", "MCCP_DATA_DIR": "custom-data",
        }):
            settings = Settings.from_env(dotenv=False)
        args = build_parser(settings).parse_args(["call", "--agent", "contoso-claims-triage"])
        self.assertEqual((args.max_tokens, args.prompt), (73, "Configured prompt"))
        self.assertEqual(budget_status(70, settings), "warn")
        self.assertEqual(settings.price_table_path, ROOT / "custom-data/prices.json")
        explicit = build_parser(settings).parse_args([
            "call", "--agent", "contoso-claims-triage", "--max-tokens", "27",
        ])
        self.assertEqual(explicit.max_tokens, 27)

    def test_private_dotenv_precedence_and_literal_values(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".env.example").write_text((ROOT / ".env.example").read_text())
            (root / ".env").write_text(
                'MCCP_CALL_PROMPT="$(printf literal)"\nMCCP_MAX_TOKENS=71\n'
            )
            (root / ".env.mccp.azure").write_text("MCCP_MAX_TOKENS=19\n")
            with patch.object(config, "REPO_ROOT", root), patch.dict(os.environ, {}, clear=True):
                settings = Settings.from_env()
                self.assertEqual(settings.max_tokens, 71)
                self.assertEqual(settings.call_prompt, "$(printf literal)")
                os.environ["MCCP_MAX_TOKENS"] = "23"
                self.assertEqual(Settings.from_env().max_tokens, 23)

    def test_invalid_runtime_overrides_fail_explicitly(self):
        for key, value in (
            ("MCCP_HTTP_TIMEOUT", "0"), ("MCCP_CHAT_TIMEOUT", "nan"),
            ("MCCP_MAX_TOKENS", "not-an-integer"), ("MCCP_DATA_DIR", ""),
            ("MCCP_WARN_PCT", "101"),
        ):
            with self.subTest(key=key), patch.dict(os.environ, {key: value}):
                with self.assertRaises(ValueError):
                    Settings.from_env(dotenv=False)

    def test_docs_have_no_merge_or_root_copy_steps(self):
        for p in [ROOT / "README.md", *ROOT.glob("docs/mccp/*.md"), ROOT / "mccp/README.md", ROOT / "infra/mccp/README.md"]:
            text = p.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"cp -r \$ADDON|MERGE\.md|Makefile\.mccp|pyproject\.mccp", str(p))

    def test_published_document_links_resolve(self):
        documents = [
            ROOT / "README.md",
            ROOT / "mccp/README.md",
            ROOT / "infra/mccp/README.md",
            *ROOT.glob("docs/mccp/[A-Z][a-z]*.md"),
        ]
        for document in documents:
            for target in re.findall(r"\[[^\]]+\]\(([^)]+)\)", document.read_text(encoding="utf-8")):
                if "://" in target or target.startswith("#"):
                    continue
                with self.subTest(document=document.name, target=target):
                    self.assertTrue((document.parent / target.split("#", 1)[0]).is_file())


if __name__ == "__main__":
    unittest.main()
