#!/usr/bin/env python3
"""Build the ChatGPT (OpenAI) plugin ZIPs, one per listed app.

Each app has two halves: a submission JSON at the repo root (dragged into the
portal's Info step) and a plugin ZIP built from its source folder here. Both
must name only tools that app's server lists, and must carry the same test
cases. `problems()` checks that; the test suite runs it for every app.

Every upload needs a new version (the portal refuses a reused one), so the build
never overwrites a release that already exists.

Usage:
    python3 chatgpt-plugin/build.py                    # check all, write each missing release
    python3 chatgpt-plugin/build.py --app india        # one app
    python3 chatgpt-plugin/build.py --check            # check only
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
RELEASES = HERE / "releases"
FIXTURES = REPO / "tests" / "fixtures"


@dataclass(frozen=True)
class App:
    """One ChatGPT listing: its plugin source, its submission JSON, its live tools."""

    key: str
    plugin: Path
    submission: Path
    tools_fixture: Path
    tools_path: tuple[str, ...]  # keys inside the fixture that lead to the tool map
    server_url: str

    @property
    def manifest(self) -> Path:
        return self.plugin / ".codex-plugin" / "plugin.json"

    def live_tools(self) -> set[str]:
        node = json.loads(self.tools_fixture.read_text())
        for key in self.tools_path:
            node = node[key]
        return set(node)


APPS: dict[str, App] = {
    "us": App(
        "us",
        HERE / "plugin",
        REPO / "chatgpt-app-submission.json",
        FIXTURES / "model_facing_text.json",
        ("US", "tools"),
        "https://mcp.vaquill.ai/mcp",
    ),
    "india": App(
        "india",
        HERE / "india",
        REPO / "chatgpt-app-submission-india.json",
        FIXTURES / "model_facing_text.json",
        ("IN", "tools"),
        "https://in-mcp.vaquill.ai/mcp",
    ),
    "regulatory": App(
        "regulatory",
        HERE / "regulatory",
        REPO / "chatgpt-app-submission-regulatory.json",
        FIXTURES / "regulatory_model_facing_text.json",
        ("tools",),
        "https://reg-mcp.vaquill.ai/mcp",
    ),
}

_TOOL_NAME = re.compile(
    r"\b((?:get|list|search|resolve|extract|count)_[a-z_]+|india_act_[a-z_]+|fetch)\b"
)
# Words matching the pattern that are not tool names.
_NOT_TOOLS = {"fetch"}  # "fetch the body" in prose; `fetch` the tool is listed anyway
_PROMO = re.compile(
    r"\b(?:credits?|pric(?:e|es|ing)|free|trial|discount|subscriptions?|promo\w*|offer|plans?)\b|\$\d",
    re.IGNORECASE,
)


def problems(app: App) -> list[str]:
    tools = app.live_tools()
    found: list[str] = []
    for path in sorted(app.plugin.rglob("*")):
        if not path.is_file() or path.suffix not in {".md", ".json"}:
            continue
        for name in sorted(set(_TOOL_NAME.findall(path.read_text())) - _NOT_TOOLS):
            if name not in tools:
                found.append(f"{path.relative_to(HERE)}: {name} is not a tool the server lists")

    manifest = json.loads(app.manifest.read_text())
    submission = json.loads(app.submission.read_text())
    sub = app.submission.name
    if set(submission["tools"]) != tools:
        missing = sorted(tools - set(submission["tools"]))
        extra = sorted(set(submission["tools"]) - tools)
        found.append(f"{sub} tools differ from the server: missing {missing}, extra {extra}")
    review = manifest["extensions"]["com.openai"]["review"]["test_cases"]
    if [c["prompt"] for c in review["positive"]] != [c["user_prompt"] for c in submission["test_cases"]]:
        found.append(f"positive test prompts differ from {sub}")
    if [c["tools_triggered"] for c in review["positive"]] != [
        c["tools_triggered"] for c in submission["test_cases"]
    ]:
        found.append(f"positive tools_triggered differ from {sub}")
    for case in submission["test_cases"]:
        for name in (t.strip() for t in case["tools_triggered"].split(",")):
            if name not in tools:
                found.append(f"{sub}: test case triggers {name}, which the server does not list")
    if [c["prompt"] for c in review["negative"]] != [
        c["user_prompt"] for c in submission["negative_test_cases"]
    ]:
        found.append(f"negative test prompts differ from {sub}")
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
        found.append(f"displayName differs from {sub}")
    if manifest["description"] != manifest["interface"]["longDescription"]:
        found.append("plugin description differs from its longDescription")
    if manifest["description"] != submission["app_info"]["description"]:
        found.append(f"plugin description differs from the {sub} description")
    servers = json.loads((app.plugin / ".mcp.json").read_text())["mcpServers"]
    if [s["url"] for s in servers.values()] != [app.server_url]:
        found.append(f".mcp.json must point at {app.server_url} only")
    # portal (mcp_auth_incomplete): a new public submission declares its auth on the server entry
    origin = app.server_url.rsplit("/", 1)[0]
    want_auth = {
        "type": "oauth",
        "authorizationUrl": f"{origin}/authorize",
        "tokenUrl": f"{origin}/token",
        "client": {"mode": "cimd"},
    }
    for name, server in servers.items():
        auth = server.get("extensions", {}).get("com.openai", {}).get("auth")
        if auth != want_auth:
            found.append(f".mcp.json server {name}: extensions.com.openai.auth must be {want_auth}")
    for path in app.plugin.rglob("*"):
        if path.is_file() and path.suffix in {".md", ".json"} and "—" in path.read_text():
            found.append(f"{path.relative_to(HERE)}: em dash")
    return found


def release_path(app: App) -> Path:
    manifest = json.loads(app.manifest.read_text())
    slug = re.sub(r"[^a-z0-9]+", "-", manifest["interface"]["displayName"].lower()).strip("-")
    return RELEASES / f"{slug}-{manifest['version']}.zip"


def build(app: App) -> Path | None:
    """Write the release ZIP, or return None when this version already has one."""
    out = release_path(app)
    if out.exists():
        return None
    RELEASES.mkdir(exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(app.plugin.rglob("*")):
            if path.is_file() and path.name != ".DS_Store":
                info = zipfile.ZipInfo(
                    str(path.relative_to(app.plugin)), date_time=(2026, 1, 1, 0, 0, 0)
                )
                info.compress_type = zipfile.ZIP_DEFLATED
                zf.writestr(info, path.read_bytes())
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", choices=sorted(APPS), action="append")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    apps = [APPS[k] for k in (args.app or APPS)]
    failed = False
    for app in apps:
        found = problems(app)
        for line in found:
            print(f"[{app.key}] {line}", file=sys.stderr)
        failed = failed or bool(found)
    if failed:
        return 1
    if not args.check:
        for app in apps:
            out = build(app)
            print(f"[{app.key}] {out or release_path(app).name + ' exists (bump version to rebuild)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
