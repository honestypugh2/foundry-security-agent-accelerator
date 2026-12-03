"""Preview the two base-repository CI fixes; write only with --apply.

The integrated repository already includes these fixes. This helper is for an
older checkout. It preserves unrelated settings and refuses conflicting Ruff
configuration rather than adding a duplicate TOML key.
"""

from __future__ import annotations

import argparse
import tomllib
from pathlib import Path

DEMO = Path(__file__).resolve().parents[1]
ROOT = DEMO.parents[1]
EXCLUSION = "demos/mccp-multicloud-control-plane"
ROLE_LINES = (
    '        "5e0bd9bd-7b93-4f28-af87-19fc36ad61bd",  # Cognitive Services OpenAI User\n',
    '        "312a565d-c81f-4fd8-895a-4e21e48d571c",  # API Management Service Contributor\n',
)


def patch_pyproject(text: str) -> str:
    config = tomllib.loads(text)
    ruff = config.get("tool", {}).get("ruff", {})
    exclusions = ruff.get("exclude", []) + ruff.get("extend-exclude", [])
    if EXCLUSION in exclusions or "demos" in exclusions:
        return text
    if "extend-exclude" in ruff:
        raise ValueError("Existing Ruff extend-exclude needs a manual merge; no files were changed")
    anchor = "[tool.ruff]\n"
    if anchor not in text:
        raise ValueError("Missing [tool.ruff] section; no files were changed")
    return text.replace(anchor, anchor + f'extend-exclude = ["{EXCLUSION}"]\n', 1)


def patch_scan(text: str) -> str:
    anchor = '        "73c42c96-874c-492b-b04d-ab87d138a893",  # Log Analytics Reader\n'
    if anchor not in text:
        raise ValueError("PUBLIC_ROLE_IDS changed; merge role IDs manually; no files were changed")
    role_block = text.split("PUBLIC_ROLE_IDS", 1)[-1].split("RULES", 1)[0]
    missing = [line for line in ROLE_LINES if line.split('"')[1] not in role_block]
    return text.replace(anchor, anchor + "".join(missing), 1)


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write the previewed CI fixes")
    args = parser.parse_args(argv)
    root = root.resolve()
    paths = (root / "pyproject.toml", root / "scripts" / "scan_public.py")
    if not all(path.is_file() for path in paths):
        parser.error("Expected the base repo root with pyproject.toml and scripts/scan_public.py")
    if any(path.is_symlink() or not path.resolve().is_relative_to(root) for path in paths):
        parser.error("Refusing to edit configuration through a symlink outside the base repo")
    originals = [path.read_text(encoding="utf-8") for path in paths]
    try:
        updated = [patch_pyproject(originals[0]), patch_scan(originals[1])]
    except ValueError as exc:
        parser.error(str(exc))
    for path, before, after in zip(paths, originals, updated):
        if before == after:
            print(f"{path.relative_to(root)}: already fixed (no change)")
        elif args.apply:
            path.write_text(after, encoding="utf-8")
            print(f"{path.relative_to(root)}: updated")
        else:
            print(f"{path.relative_to(root)}: WOULD update")
    if not args.apply:
        print("Preview only; nothing was written. Re-run with --apply to write the CI fixes.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
