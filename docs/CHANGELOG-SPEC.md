# Specification changes

| Version | Date | Section | Change | Reason |
|---|---|---|---|---|
| 1.0 | 2026-12-21 | all | Initial specification, committed before implementation | — |
| 1.1 | 2026-12-21 | §4 | Added output shapes, tool descriptions, `BUSY`/`INTERNAL` errors and error check order | Brief requires output schemas and defined error behaviour; v1.0 only named the outputs |
| 1.1 | 2026-12-21 | §3 | Defined seed data (2 nonprofits, fixture staff ids, funds) and reset behaviour | Tests and demo need fixed identities; v1.0 left them to the implementer |
| 1.1 | 2026-12-21 | §2 | Added `busy_timeout`/WAL and `BUSY` outcome to the competing-approval design | Without a timeout, the second concurrent approval fails with "database is locked" instead of a clean result |
| 1.1 | 2026-12-21 | §5 | Missing/unknown identity: server starts, every tool returns `UNAUTHENTICATED` | v1.0 said both "refuse to start" and "each tool checks"; refusing to start makes the failure untestable over MCP |
| 1.1 | 2026-12-21 | §1 | Added REQ-16 (no edits) and REQ-17 (discoverable tools with schemas); fixed A3 wording; added A6 (amounts as strings) and A7 (UTC) | Brief rules not yet traced to a requirement ID; A3 wrongly said "any role" may approve |
| 1.1 | 2026-12-21 | §6 | Added REQ column; AC-17 (no edit tools), AC-18 (reset repeatable); sharper AC-06, AC-12, AC-13 | Brief asks to connect requirement IDs to tests; v1.0 ACs had no REQ link |
| 1.1 | 2026-12-21 | §7 | Task table with dependencies and gates | Brief asks for dependencies explicitly |
| 1.1 | 2026-12-21 | §9 | Added Q8 (multiple open requests per participant) | Gap found in review |
| 1.1 | 2026-12-21 | (outside spec) | Added an optional local web dashboard (`bridge_mcp.webui`) over the same Service layer | Requested for a customer-facing demo. The brief lists frontend as out of scope and unscored; the MCP server remains the deliverable and the dashboard adds no business rules |
| 1.1 | 2026-12-21 | (outside spec) | Hosted the optional dashboard on GitHub Pages; the Python Service runs in-browser via Pyodide | Requested public demo link. Brief lists remote hosting as out of scope; the MCP server is unchanged and still runs locally over stdio |
