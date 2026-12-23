#!/usr/bin/env python3
"""Media MCP credential threading tests; no network or real keys.

Run in the skill-runner container with the working tree mounted at /src:
  PYTHONPATH=/src python3 /src/tests/test_mcp_auth_headers.py
"""
import os
import sys
import tempfile

os.environ.setdefault("SKILL_RUNNER_LOG_DIR", "/tmp/sr-test-logs")
os.environ.setdefault("MEMORY_USER_KEYS", "chuck=TEST_CHUCK,service=TEST_SERVICE")
os.environ.setdefault("KEY_CHUCK", "test-chuck-key")
os.environ.setdefault("KEY_SERVICE", "test-service-key")
os.environ.setdefault("SKILL_RUNNER_API_KEY", "test-chuck-key,test-service-key")
os.environ.setdefault("MEMORY_ADMIN_API_KEY", "test-admin-key")
os.environ.setdefault("SESSIONS_DATA_ROOT", tempfile.mkdtemp(prefix="mcp-auth-test-"))
os.environ.setdefault("MEMORY_ENABLED", "false")
os.environ.setdefault("LITELLM_API_KEY", "test-master-key")

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import main  # noqa: E402


def check(name, condition):
    if not condition:
        raise AssertionError(name)
    print("PASS", name)


caller = main.LiteLLMClient(api_key="test-caller-key", user_id="chuck")
headers = caller._mcp_headers()
check("explicit caller key is forwarded to media", headers[
    "x-mcp-mcp_media-authorization"] == "Bearer test-caller-key")
check("ordinary request auth remains caller-scoped", headers[
    "Authorization"] == "Bearer test-caller-key")

internal = main.LiteLLMClient()
headers = internal._mcp_headers()
check("no-key client does not forward master key to media", headers[
    "x-mcp-mcp_media-authorization"] != "Bearer test-master-key")
check("no-key media credential is fail-closed", headers[
    "x-mcp-mcp_media-authorization"].startswith("Bearer __skill_runner_caller_key_required__"))
check("other MCP traffic retains existing master auth", headers[
    "Authorization"] == "Bearer test-master-key")

wrapper = main._SyncLiteLLMWrapper(internal)
check("sync wrapper preserves no-caller identity", wrapper._caller_api_key is None)
caller_wrapper = main._SyncLiteLLMWrapper(caller)
check("sync wrapper preserves explicit caller identity", caller_wrapper._caller_api_key == "test-caller-key")
print("skill-runner MCP auth header tests: PASS")
