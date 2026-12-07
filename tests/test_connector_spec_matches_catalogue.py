"""The Harvey spec catalogue must list exactly the tools the server publishes.

Harvey disables any tool that is missing from the uploaded PDF, so a drifted
`docs/connector-spec/catalogue.json` means live tools are dead in Harvey.
Offline: the server is built from the committed OpenAPI fixture with mocked
fetches, the same way `test_server_surface_snapshot.py` does it.
"""

from __future__ import annotations

import json
import pathlib

import pytest
from fastmcp import Client

from tests.test_resources_and_prompts import _server

_CATALOGUE = pathlib.Path(__file__).resolve().parents[1] / "docs" / "connector-spec" / "catalogue.json"
_REGENERATE = (
    "regenerate the Harvey spec: python scripts/connector_spec/build.py and re-upload the PDF"
)


async def test_the_harvey_spec_catalogue_matches_the_published_tools(
    monkeypatch: pytest.MonkeyPatch, respx_mock
) -> None:
    if not _CATALOGUE.exists():
        pytest.skip(f"{_CATALOGUE} is absent; it is committed once the spec is first generated")

    server = _server("US", monkeypatch, respx_mock)
    async with Client(server) as client:
        published = [t.name for t in await client.list_tools()]
    recorded = [t["name"] for t in json.loads(_CATALOGUE.read_text(encoding="utf-8"))["tools"]]

    assert set(published) == set(recorded), (
        f"The Harvey spec lists the wrong tools. Added={sorted(set(published) - set(recorded))}, "
        f"removed={sorted(set(recorded) - set(published))}. Harvey disables unlisted tools: {_REGENERATE}"
    )
    assert published == recorded, (
        f"tools/list order differs from the Harvey spec catalogue: {_REGENERATE}"
    )


def test_every_catalogue_tool_has_a_documented_return_shape() -> None:
    """A tool whose return shape could not be determined is a hole in the PDF."""
    if not _CATALOGUE.exists():
        pytest.skip(f"{_CATALOGUE} is absent; it is committed once the spec is first generated")
    catalogue = json.loads(_CATALOGUE.read_text(encoding="utf-8"))
    undetermined = [
        t["name"] for t in catalogue["tools"] if not (catalogue.get("returns", {}).get(t["name"]) or {}).get("schema")
    ]
    assert not undetermined, (
        f"No return shape for {undetermined}. Add a CUSTOM_RETURNS entry in "
        f"scripts/connector_spec/build.py for a code-defined tool, or {_REGENERATE}"
    )


def test_no_tool_argument_has_an_empty_description() -> None:
    """An argument Harvey's reviewers cannot read about is a tool they will not trust."""
    if not _CATALOGUE.exists():
        pytest.skip(f"{_CATALOGUE} is absent; it is committed once the spec is first generated")
    import importlib.util

    path = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "connector_spec" / "build.py"
    spec = importlib.util.spec_from_file_location("connector_spec_build", path)
    assert spec and spec.loader
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    empty = build.empty_argument_descriptions(json.loads(_CATALOGUE.read_text(encoding="utf-8")))
    assert not empty, f"Arguments with an empty description (fix the tool's schema, then {_REGENERATE}): {empty}"
