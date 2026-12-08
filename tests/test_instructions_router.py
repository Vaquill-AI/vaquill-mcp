"""The task router in each host's instructions names only tools that host lists."""

from __future__ import annotations

import json
import pathlib
import re

import pytest

from vaquill_mcp.instructions import _ROUTES, instructions_for

_FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"
_NAME = re.compile(r"\b((?:get|list|search|resolve|extract|count)_[a-z_]+)\b")


def _tools(key: str) -> set[str]:
    if key == "REG":
        return set(json.loads((_FIXTURES / "regulatory_model_facing_text.json").read_text())["tools"])
    return set(json.loads((_FIXTURES / "model_facing_text.json").read_text())[key]["tools"])


@pytest.mark.parametrize("key", sorted(_ROUTES))
def test_every_tool_the_router_names_is_listed_by_that_host(key: str) -> None:
    named = set(_NAME.findall(instructions_for(key)))
    assert named, key
    assert named - _tools(key) == set()


def test_the_instructions_stay_short() -> None:
    """Sent once per session to every client; a few hundred tokens at most."""
    for key in _ROUTES:
        assert len(instructions_for(key)) < 1600, key
