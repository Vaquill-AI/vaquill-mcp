"""Each ChatGPT plugin ZIP source names only live tools and matches its submission JSON.

A tool rename once left the uploaded plugin's skills calling eight retired tools
(2026-12-08). The build refuses that, and so does this test, for every listed
app (US, India, Indian regulatory).
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys

import pytest

_BUILD = pathlib.Path(__file__).resolve().parent.parent / "chatgpt-plugin" / "build.py"


def _load():
    spec = importlib.util.spec_from_file_location("chatgpt_plugin_build", _BUILD)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    # Registered before exec: the build's dataclass looks its module up there.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_APPS = sorted(_load().APPS)


@pytest.mark.parametrize("app", _APPS)
def test_the_plugin_names_only_live_tools_and_matches_the_submission(app: str) -> None:
    build = _load()
    assert build.problems(build.APPS[app]) == []


@pytest.mark.parametrize("app", _APPS)
def test_the_current_version_has_a_release_zip(app: str) -> None:
    build = _load()
    assert build.release_path(build.APPS[app]).exists(), (
        f"run python3 chatgpt-plugin/build.py --app {app}"
    )


def test_each_app_has_its_own_plugin_id() -> None:
    """The manifest `name` is the plugin's id in the portal: two apps sharing one
    would make the second upload a new version of the first."""
    import json

    build = _load()
    names = [json.loads(a.manifest.read_text())["name"] for a in build.APPS.values()]
    assert len(set(names)) == len(names), names
