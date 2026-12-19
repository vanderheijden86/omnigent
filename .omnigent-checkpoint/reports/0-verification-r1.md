# omnigent-09c.1 review round 1 fixes (implementer)
file: docs/architecture/kubernetes-sandbox.md sha256=1d9a8140b3ace9958fdd1003670a7f66f641d09e8ee8c484f07219c9c8185b57
Fixed: 201 vs provisioning channel; raw token hashed in register_managed_host; clone broker semantics (configure_clone_credentials); host vs session readiness with conditional runner/tunnel wait; Pod discovery at start and after 404, per-request timeouts can overrun deadline; _terminal_failure reads Pod status only; HTTPException detail kept, teardown best effort; HostProcess._handle_launch/_spawn_runner_proc cited.
- identifiers: 13 new names checked in cited files, 0 failures; all cited repo paths exist; hostUsers absent by design.
- mermaid (mmdc via npx, --no-sandbox): 4 diagrams, 4 exit 0, 0 "Syntax error", messages rendered = source arrows (18/16/9/7).
- pre-commit 4.7.0 run --files <doc>: exit 0; passed 4, failed 0, skipped 26.
- manual: trailing whitespace 0, em dashes 0, mermaid semicolons 0, final newline yes, TOC links 19 / missing 0.
- software tests/build/preview: not_applicable (docs only).
