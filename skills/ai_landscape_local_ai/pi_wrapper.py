#!/usr/bin/env python3
"""Thin pi delegation wrapper for the AI landscape skill-runner job.

Pi agents should normally invoke the job through the existing LiteLLM MCP
skill gateway.  This module is provided for local pi wrappers/tests that need
the same runner contract without duplicating pipeline logic.
"""
from __future__ import annotations

from typing import Any

try:
    from .skill import run as _engine_run
except ImportError:  # pragma: no cover
    from skill import run as _engine_run


class _NullJob:
    def add_log(self, message: str) -> None:
        return None


def run(params: dict[str, Any], job: Any = None, litellm_client: Any = None) -> dict[str, Any]:
    return _engine_run(dict(params or {}), job or _NullJob(), litellm_client=litellm_client)


if __name__ == "__main__":
    import json
    import sys

    params = json.loads(sys.argv[1]) if len(sys.argv) > 1 else {}
    print(json.dumps(run(params), indent=2, sort_keys=True))
