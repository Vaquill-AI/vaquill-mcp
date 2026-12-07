#!/usr/bin/env python3
"""Build the ChatGPT (OpenAI) plugin ZIP from chatgpt-plugin/plugin/.

The ZIP is the second half of the ChatGPT submission; chatgpt-app-submission.json
at the repo root is the first. Both must name only tools the server lists, and
must carry the same test cases. `problems()` checks that; the test suite runs it.

Every upload needs a new version (the portal refuses a reused one), so the build
refuses to overwrite a release that already exists.

Usage:
    python3 chatgpt-plugin/build.py            # check, then write releases/<name>-<version>.zip
    python3 chatgpt-plugin/build.py --check    # check only
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
PLUGIN = HERE / "plugin"
RELEASES = HERE / "releases"
MANIFEST = PLUGIN / ".codex-plugin" / "plugin.json"
SUBMISSION = REPO / "chatgpt-app-submission.json"
TOOLS_FIXTURE = REPO / "tests" / "fixtures" / "model_facing_text.json"

_TOOL_NAME = re.compile(r"\b((?:get|list|search|resolve|extract|count)_[a-z_]+|fetch)\b")
# Words matching the pattern that are not tool names.
_NOT_TOOLS = {"fetch"}  # "fetch the body" in prose; `fetch` the tool is listed anyway
_PROMO = re.compile(
    r"\b(?:credits?|pric(?:e|es|ing)|free|trial|discount|subscriptions?|promo\w*|offer|plans?)\b|\$\d",
    re.IGNORECASE,
)


def live_tools() -> set[str]:
    return set(json.loads(TOOLS_FIXTURE.read_text())["US"]["tools"])


def problems() -> list[str]:
    tools = live_tools()
    found: list[str] = []
    for path in sorted(PLUGIN.rglob("*")):
        if not path.is_file() or path.suffix not in {".md", ".json"}:
            continue
        for name in sorted(set(_TOOL_NAME.findall(path.read_text())) - _NOT_TOOLS):
            if name not in tools:
                found.append(f"{path.relative_to(HERE)}: {name} is not a tool the server lists")

    manifest = json.loads(MANIFEST.read_text())
    submission = json.loads(SUBMISSION.read_text())
    review = manifest["extensions"]["com.openai"]["review"]["test_cases"]
    if [c["prompt"] for c in review["positive"]] != [c["user_prompt"] for c in submission["test_cases"]]:
        found.append("positive test prompts differ from chatgpt-app-submission.json")
    if [c["tools_triggered"] for c in review["positive"]] != [
        c["tools_triggered"] for c in submission["test_cases"]
    ]:
        found.append("positive tools_triggered differ from chatgpt-app-submission.json")
    if [c["prompt"] for c in review["negative"]] != [
        c["user_prompt"] for c in submission["negative_test_cases"]
    ]:
        found.append("negative test prompts differ from chatgpt-app-submission.json")
    for i, prompt in enumerate(manifest["interface"]["defaultPrompt"], 1):
        if len(prompt) > 128:  # portal: "Prompt must be 128 characters or fewer"
            found.append(f"conversation starter {i} is {len(prompt)} characters (limit 128)")
    # portal: no pricing, subscription offers or temporary promotions in the description
    described = {
        "plugin description": manifest["description"],
        "plugin longDescription": manifest["interface"]["longDescription"],
        "plugin shortDescription": manifest["interface"]["shortDescription"],
        "submission description": submission["app_info"]["description"],
    }
    for where, text in described.items():
        hit = _PROMO.search(text)
        if hit:
            found.append(f"{where} mentions pricing or a promotion ({hit.group(0)!r})")
    if manifest["interface"]["displayName"] != submission["app_info"]["display_name"]:
        found.append("displayName differs from chatgpt-app-submission.json")
    for path in PLUGIN.rglob("*"):
        if path.is_file() and path.suffix in {".md", ".json"} and "—" in path.read_text():
            found.append(f"{path.relative_to(HERE)}: em dash")
    return found


def release_path() -> Path:
    manifest = json.loads(MANIFEST.read_text())
    slug = re.sub(r"[^a-z0-9]+", "-", manifest["interface"]["displayName"].lower()).strip("-")
    return RELEASES / f"{slug}-{manifest['version']}.zip"


def build() -> Path:
    out = release_path()
    if out.exists():
        raise SystemExit(f"{out.name} exists. Bump version in {MANIFEST.relative_to(REPO)}.")
    RELEASES.mkdir(exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(PLUGIN.rglob("*")):
            if path.is_file() and path.name != ".DS_Store":
                info = zipfile.ZipInfo(str(path.relative_to(PLUGIN)), date_time=(2026, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                zf.writestr(info, path.read_bytes())
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    found = problems()
    for line in found:
        print(line, file=sys.stderr)
    if found:
        return 1
    if not args.check:
        print(build())
    return 0


if __name__ == "__main__":
    sys.exit(main())
