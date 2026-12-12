"""Run the pure Learner-State suites without the framework, pytest, or a database.

Three things normally stand between these tests and a bare machine:

1. `ai/__init__.py` imports the whole AI stack, so importing `ai.knowledge`
   normally needs pydantic_ai et al. The core needs none of it (see
   `ai/knowledge/PORTABLE.md`), so this inserts a bare parent package into
   `sys.modules` — exactly what an empty `ai/__init__.py` would do.
2. No SQLAlchemy, no asyncpg: none of these modules import them.
3. No pytest: the one thing the suites need from it is `raises`, and a missing
   test runner must not be the reason a claim goes unchecked, so a minimal shim
   is installed when pytest is absent.

Usage (from backend/):  python scripts/check_knowledge_core.py
Exit code 0 means every `test_*` in every listed module passed.
"""

from __future__ import annotations

import importlib
import sys
import traceback
import types
from contextlib import contextmanager
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")

if "ai" not in sys.modules:
    parent = types.ModuleType("ai")
    parent.__path__ = [str(BACKEND / "ai")]  # type: ignore[attr-defined]
    sys.modules["ai"] = parent

try:  # a real pytest wins when it is installed
    import pytest  # noqa: F401
except ImportError:  # pragma: no cover - the point of the harness
    shim = types.ModuleType("pytest")

    @contextmanager
    def raises(expected):
        try:
            yield
        except expected:
            return
        raise AssertionError(f"expected {expected.__name__}")

    shim.raises = raises  # type: ignore[attr-defined]
    shim.fixture = lambda *a, **k: (lambda fn: fn)  # type: ignore[attr-defined]
    sys.modules["pytest"] = shim

MODULES = (
    "tests.ai.knowledge.test_state",
    "tests.ai.test_knowledge_audit",
    "tests.ai.test_knowledge_review",
)


def main() -> int:
    total = 0
    failed: list[tuple[str, str]] = []
    for module_name in MODULES:
        module = importlib.import_module(module_name)
        cases = sorted(
            (name, getattr(module, name)) for name in dir(module) if name.startswith("test_")
        )
        if not cases:
            print(f"no test_* functions found in {module_name}")
            return 1
        total += len(cases)
        for name, case in cases:
            try:
                case()
            except Exception:  # noqa: BLE001 - one failure must not hide the rest
                failed.append((f"{module_name}::{name}", traceback.format_exc(limit=3)))

    for name, detail in failed:
        print(f"FAIL {name}\n{detail}")
    print(f"{total - len(failed)}/{total} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
