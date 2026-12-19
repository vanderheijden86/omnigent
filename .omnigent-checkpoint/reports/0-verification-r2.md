# omnigent-09c.1 review round 2 fixes (implementer)
file: docs/architecture/kubernetes-sandbox.md sha256=417842f3d5f68de844d62d1ff8eb42312e1286acdf7eb9b83d21c388abd1bc39
Fixed: runner tunnel success vs timeout branches (timeout returns after failure, no ready) in diagrams 1-3 and sections 4/7; token expiry (resolve_launch_token) vs Job activeDeadlineSeconds termination; best-effort broker install via _git_config, shared helper may persist; harness check only when frame.harness set, zygote may parent runner; workspace -> launch_managed_host -> ManagedHostLaunch -> _provision_managed_sandbox.
- identifiers/paths: all cited paths exist, all names found (hostUsers absent by design); new names checked: _ensure_zygote_started, fork_runner, ZygoteUnavailable, RUNNER_PARENT_PID_ENV_VAR, resolve_launch_token, _git_config.
- mermaid (mmdc via npx, --no-sandbox): 4 diagrams, 4 exit 0, 0 "Syntax error", messages rendered = source arrows (20/21/12/7).
- pre-commit 4.7.0 run --files <doc>: exit 0; passed 4, failed 0, skipped 26.
- manual: trailing whitespace 0, em dashes 0, mermaid semicolons 0, final newline yes, TOC links 19 / missing 0.
- software tests/build/preview: not_applicable (docs only).
