# How AI was used

Tool: Claude Code (Claude Opus 5.5) in the Claude desktop app, working in the repository with shell access.
I reviewed every change and ran every check myself; claims below are backed by the files and outputs named.

## 1. Requirements and specification
- **Prompt (excerpt):** "Create a plan or README for the take-home" with the brief attached; later "Review spec first."
- **Result:** The AI drafted SPEC.md v1.0 from the brief, then reviewed it line by line against the brief and found
  10 gaps, fixed in v1.1 (see [CHANGELOG-SPEC.md](CHANGELOG-SPEC.md)).
- **Correction:** v1.0 assumption A3 said "any role may approve" — wrong against the brief's permission rules. Also
  v1.0 said a missing identity both "refuses to start" and "is checked per tool", which contradict each other.
- **Evidence:** the brief's permission list; the v1.0 → v1.1 diff in git history.

## 2. Implementation planning and coding
- **Context:** The plan assumed the MCP Python SDK's `FastMCP` class. Pip installed `mcp==2.4.0`.
- **Result:** Before writing the server, the AI read the installed SDK source instead of relying on memory.
  `mcp/server/fastmcp.py` in 2.x only raises `ModuleNotFoundError` ("FastMCP was renamed to MCPServer"), so the
  server uses `mcp.server.mcpserver.MCPServer`. Reading `func_metadata.py` also showed that (a) arguments are
  validated before the tool body runs and (b) unknown arguments are silently ignored. Either would break the spec
  (check order identity → role → arguments; reject unknown fields), so `BridgeServer.call_tool` authenticates,
  authorises and rejects unknown arguments before handing over to the SDK.
- **Evidence:** `test_mcp::test_check_order_identity_before_role_before_arguments` and
  `test_numeric_amount_and_unknown_arguments_rejected` pass; they would fail without the override.

## 3. Debugging and verification
- **Context:** All concurrency tests passed on the first run — which alone does not prove they can fail.
- **Result:** The AI proposed a mutation check: temporarily replace `BEGIN IMMEDIATE` with `BEGIN`, re-run the
  concurrency tests, then restore.
- **Evidence:** with the mutation, `test_competing_approvals_threads` failed with
  `sqlite3.OperationalError: database is locked`; restored, all 95 tests pass ([test-results.txt](test-results.txt)).
- **Also debugged:** the first virtual environment failed with `No module named 'pip._internal.utils'`. Cause: the
  project folder's long path exceeded Windows' 260-character limit inside the venv. Fix: venv at a short path
  (`%USERPROFILE%\.venvs\emergency_funding`), documented in the README.
