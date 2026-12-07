"""The ChatGPT plugin ZIP source names only live tools and matches the submission JSON.

A tool rename once left the uploaded plugin's skills calling eight retired tools
(2026-12-08). The build refuses that, and so does this test.
"""

from __future__ import annotations

import importlib.util
import pathlib

_BUILD = pathlib.Path(__file__).resolve().parent.parent / "chatgpt-plugin" / "build.py"


def _load():
    spec = importlib.util.spec_from_file_location("chatgpt_plugin_build", _BUILD)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_the_plugin_names_only_live_tools_and_matches_the_submission() -> None:
    assert _load().problems() == []


def test_the_current_version_has_a_release_zip() -> None:
    build = _load()
    assert build.release_path().exists(), "run python3 chatgpt-plugin/build.py"
