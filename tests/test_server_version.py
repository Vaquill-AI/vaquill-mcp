"""`serverInfo.version` is the package version on every mount.

Until 2026-12-07 no mount passed `version=` to `FastMCP`, so `initialize` answered with the
fastmcp library's own version (`4.2.4`), which says nothing about which catalogue a client is
talking to. Two checks: every `FastMCP(...)` call in the package passes `version=`, and a built
server reports `__version__`.
"""

from __future__ import annotations

import ast
import json
import os
import pathlib
from unittest.mock import patch

from vaquill_mcp import __version__
from vaquill_mcp import server as server_module

_SRC = pathlib.Path(__file__).resolve().parent.parent / "src" / "vaquill_mcp"
_FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"


def _fastmcp_calls() -> list[tuple[str, ast.Call]]:
    calls = []
    for path in sorted(_SRC.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and getattr(node.func, "id", None) == "FastMCP"
            ):
                calls.append((path.name, node))
    return calls


def test_every_fastmcp_mount_passes_a_version() -> None:
    calls = _fastmcp_calls()
    # server, remote, tribunals and regulatory: a vacuous pass would find none.
    assert {name for name, _ in calls} >= {
        "server.py",
        "remote.py",
        "tribunals.py",
        "regulatory.py",
    }
    missing = [
        name for name, call in calls if "version" not in {k.arg for k in call.keywords}
    ]
    assert not missing, f"FastMCP(...) without version= in {missing}"


def test_the_built_us_server_reports_the_package_version() -> None:
    spec = json.loads((_FIXTURES / "openapi_us.json").read_text())
    with (
        patch.dict(os.environ, {"VAQUILL_API_KEY": "vq_key_test"}),
        patch.object(server_module, "_fetch_openapi_spec", return_value=spec),
        patch.object(server_module, "_fetch_full_costs", return_value=[]),
    ):
        server = server_module.create_server("US")
    assert server.version == __version__
    assert not __version__.startswith("4.")  # never the fastmcp library version


def test_server_json_carries_the_package_version() -> None:
    doc = json.loads((_SRC.parent.parent / "server.json").read_text())
    assert doc["version"] == __version__
    assert {p["version"] for p in doc.get("packages", [])} <= {__version__}
