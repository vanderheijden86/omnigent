# Upstream contributions: Kubernetes runner and sandbox path

This list names the changes this fork (`vanderheijden86/omnigent`) carries that
the upstream project (`omnigent-ai/omnigent`) could take. For each one it gives
what the change does, where it lives in the fork, its scope, what upstream would
need before accepting it, and the order to send it in.

Evidence was gathered on 2026-12-19 against upstream `main` at `30ba9c0ab`,
fetched the same day. Fork commits live on branches of
`https://github.com/vanderheijden86/omnigent.git` (`origin`). Upstream commits
resolve after `git fetch https://github.com/omnigent-ai/omnigent.git main`.

## Contents

- [Summary](#summary)
- [How the fork's changes were found](#how-the-forks-changes-were-found)
- [Requirements shared by every entry](#requirements-shared-by-every-entry)
- [1. Link the missing provider guides in deploy/README.md](#1-link-the-missing-provider-guides-in-deployreadmemd)
- [2. Configurable Runner Pod seccomp profile](#2-configurable-runner-pod-seccomp-profile)
- [3. Honour CODEX_HOME when detecting a Codex login](#3-honour-codex_home-when-detecting-a-codex-login)
- [4. Deployment-named Codex login source](#4-deployment-named-codex-login-source)
- [5. Kubernetes sandbox launch guide](#5-kubernetes-sandbox-launch-guide)
- [6. Runner lifecycle guide](#6-runner-lifecycle-guide)
- [7. Session volume grants and managed-host session scope](#7-session-volume-grants-and-managed-host-session-scope)
- [Not to send: codex-native app-server under os_env.sandbox](#not-to-send-codex-native-app-server-under-os_envsandbox)
- [Send order](#send-order)
- [Gaps no fork branch addresses](#gaps-no-fork-branch-addresses)
- [How this list was checked](#how-this-list-was-checked)
- [Limitations](#limitations)

## Summary

The fork carries four code branches and three documentation commits that
upstream does not have. All four code branches conflict with upstream `main`
and need a rebase. One of them has been superseded by a different upstream
design and should not be sent.

| # | Change | Fork branch | Commits | Size | Risk | Send |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Link missing provider guides | `main` | `10839ab84` | +2 / -2, 1 file | Very low | 1st |
| 2 | Configurable Runner Pod seccomp profile | `feat/kubernetes-sandbox-seccomp-profile` | `cad831594` | +97 / -1, 5 files | Low | 2nd |
| 3 | Honour `CODEX_HOME` in Codex login detection | `fix/codex-auth-home-for-managed-runners` | `f3d44b05f` | +42 / -3, 2 files | Low | 3rd |
| 4 | Deployment-named Codex login source | `fix/codex-auth-home-for-managed-runners` | `5fb055c88` | +65, 2 files | Medium | 4th |
| 5 | Kubernetes sandbox launch guide | `main` | `884063406` | +718, 1 file | Low, stale | 5th |
| 6 | Runner lifecycle guide | `main` | `4acf6d1c9` | +827, 1 file | Low, stale | 6th |
| 7 | Session volume grants and session scope | `docs/omnigent-architecture-research` | `8255bc02d`, `c6d6b6a83`, `58ada1de8`, `d3bacaae7`, `790fd23ed` | +1,906 / -47, 27 files | High | 7th, after a design issue |
| - | codex-native app-server under `os_env.sandbox` | `worktree-omni-sandbox-codex-spawn` | `3be5650e2` | +541 / -3, 2 files | n/a | Do not send |

## How the fork's changes were found

- `git ls-remote --heads` on `origin` returned 1,620 branches and on
  `upstream` 5,014. 87 branch names exist only on `origin`, and 82 shared names
  point at different commits. These 169 branches were fetched and classified
  by their commits after the merge base with `upstream/main`.
- **Fork-authored work.** Only these branches hold commits by the fork owner
  (`vanderheijden86`) or the lane bot:
  - the four code branches in the summary table;
  - `main` and the lane branches `omnigent/omnigent-vsi`,
    `omnigent/omnigent-09c.1` and `omnigent/omnigent-09c.2`, which hold the
    pre-squash versions of the three documentation commits;
  - `omnigent-checkpoints/*`, the lanes' unapproved checkpoint refs, which are
    not contributions.
- **Upstream branches left in the fork.** The other 76 origin-only branches
  (for example `fix/33603593167` and the rest of the `fix/336…` series,
  authored by `omni-resolve-agent[bot]`) are authored by upstream
  contributors and bots, and their tips date from 2026-08-30 to 2026-09-05,
  before or at the fork point. They are upstream branches copied when the fork
  was made and deleted upstream since. For 31 of them every commit subject
  matches a commit on `upstream/main`, so they were merged. The other 45 have
  no subject match: they were closed unmerged or squashed under another title.
  Either way they are not fork work.
- **Stale mirrors.** The 82 shared names with different commits are upstream
  branches whose fork copy stopped at or before 2026-09-05 while upstream moved
  on. None holds a fork-authored commit apart from `main`.
- Fork point of `main`: `2e931d11e` (2026-09-05). Three of the code branches
  start there. `docs/omnigent-architecture-research` starts at upstream
  `4b38027ea` (2026-09-08). Upstream `main` is 5,913 and 5,846 commits ahead of
  those two bases.

## Requirements shared by every entry

These come from upstream `CONTRIBUTING.md` and
`.github/pull_request_template.md` at `30ba9c0ab`.

- **DCO sign-off with a real name.** The DCO check blocks merging unsigned
  commits, and pseudonymous contributions are not accepted. None of the eleven
  fork commits in this list has a `Signed-off-by` line. The three documentation
  commits are authored by `omnigent-lanes-vanderheijden86[bot]`. Every change
  must be recommitted by a human author with `git commit -s`.
- **Agent trailers removed.** `cad831594` and `3be5650e2` end with
  `Co-Authored-By: Claude …` and `Claude-Session: https://claude.ai/code/…`
  trailers. Drop both before sending. The session link is a private URL and
  says nothing to an upstream reviewer.
- **Fork-internal references removed.** Commit bodies cite fork Beads ids
  (`Refs: omnigent-config-ywj.11`, `Refs: omnigent-config-5pt.3.5`,
  `Refs: omnigent-vsi` and others) and fork PR numbers (`#1` to `#3`).
- **One branch per entry, cut from upstream `main`.** No fork branch applies
  cleanly. `git merge-tree` against `upstream/main` reports content conflicts
  for every code branch (listed per entry below).
- **An issue for code changes.** The PR template waives the linked issue only
  for `Refactor / chore`, `Docs` and `Test / CI` changes, and `CONTRIBUTING.md`
  asks for an issue first on larger changes. Entries 2, 3, 4 and 7 need one.
- **PR template filled in full**, including Test Plan and the Release notes
  choice.

## 1. Link the missing provider guides in deploy/README.md

**What it changes.** Two lines in `deploy/README.md`. The "Cloud Run /
Kubernetes / other" row links `kubernetes/README.md`, and the "See the modal,
daytona, blaxel, and islo guides" sentence gains the `boxlite`, `cwsandbox` and
`openshell` guides.

**Fork files and commits.** `deploy/README.md`, commit `10839ab84` on `main`.

**Scope.** +2 / -2. Risk: very low, links only. Tests: none apply.

**Still needed upstream.** Yes. Upstream `deploy/README.md` line 135 still has
no Kubernetes link, and line 535 still lists only modal, daytona, blaxel and
islo.

**What upstream needs to accept it.** A rewrite against upstream's file, which
changed by +267 / -14 since the fork point. The provider sentence must also
name the guides upstream added since: `e2b`, `gensee`, `microsandbox` and
`aws-lambda-microvm`. Docs PRs need no issue.

**Order.** First. It needs nothing else and gives maintainers a small first
review from this contributor.

## 2. Configurable Runner Pod seccomp profile

**What it changes.** Adds an optional `sandbox.kubernetes.seccomp_profile` to
the server config. `build_job_manifest` hardcoded
`seccompProfile: {type: RuntimeDefault}` on every Runner Pod. The commit
message gives the reason this matters: `RuntimeDefault` denies
`unshare(CLONE_NEWUSER)`, so the in-Pod `linux_bwrap` backend cannot start, and
an agent whose `os_env` asks for a sandbox fails at spawn. An operator can now
supply a `Localhost` profile (`RuntimeDefault` plus the user-namespace and mount
syscalls). An absent key keeps `RuntimeDefault`, so existing deployments get the
same manifest. The key mirrors the shape and defaulting of `runtime_class`.
`_parse_kubernetes_seccomp_profile` validates it at config load: `type` must be
`RuntimeDefault`, `Localhost` or `Unconfined`, and `localhostProfile` is
required for `Localhost` and rejected otherwise. The value goes through the
shared `_kubernetes_launcher_factory`, so both the `kubernetes` and
`agent_sandbox` providers honour it.

**Fork files and commits.** Commit `cad831594` on
`feat/kubernetes-sandbox-seccomp-profile`:

- `omnigent/onboarding/sandboxes/kubernetes.py` (+11 / -1)
- `omnigent/server/managed_hosts.py` (+61)
- `tests/onboarding/sandboxes/test_kubernetes.py` (+15)
- `tests/server/helpers.py` (+3)
- `tests/server/test_managed_hosts.py` (+7)

The branch also carries `5fb055c88` and `f3d44b05f` underneath. They touch
different files, and `cad831594` applies cleanly to the fork point without
them (`git merge-tree --merge-base=cad831594^ 2e931d11e cad831594` exits 0),
so it can go as its own PR.

**Scope.** +97 / -1 in 5 files. Two new tests in `test_kubernetes.py`
(`test_build_job_manifest_omits_seccomp_profile_key_uses_runtime_default`,
`test_build_job_manifest_seccomp_profile_localhost_is_used_verbatim`) plus
config-parse cases in `test_managed_hosts.py`. Risk: low. The default path is
unchanged, and the new path is opt-in.

**Still needed upstream.** Yes. `build_job_manifest` in upstream
`omnigent/onboarding/sandboxes/kubernetes.py` still hardcodes
`"seccompProfile": {"type": "RuntimeDefault"}` (line 1007 at `30ba9c0ab`), and
no file under upstream `omnigent/` mentions `seccomp_profile` or
`localhostProfile`.

**What upstream needs to accept it.**

- Rebase onto upstream `main`. `git merge-tree` reports content conflicts in
  `omnigent/onboarding/sandboxes/kubernetes.py`,
  `omnigent/server/managed_hosts.py`,
  `tests/onboarding/sandboxes/test_kubernetes.py` and `tests/server/helpers.py`.
  Upstream changed `kubernetes.py` in 11 commits since the fork point, for
  example tolerations (`2f32d474e`) and the bounded HOME `emptyDir`
  (`779a380b2`).
- An issue first, describing the `linux_bwrap` failure under `RuntimeDefault`.
  Reviewers will want an example `Localhost` profile and the node setup it
  needs, because the profile file must exist on every node.
- Settle `Unconfined`. The `sandbox-runners` overlay labels the namespace
  `pod-security.kubernetes.io/enforce: restricted`, and Pod Security
  `restricted` rejects `Unconfined`. Either drop it from the allowed values or
  document that it needs a namespace with a lower Pod Security level.
- Documentation of the new key next to `runtime_class` in the Kubernetes
  deployment docs. The commit adds none.
- DCO sign-off, trailer removal, PR template.

**Order.** Second. It is the smallest code change and the one that motivated
the Kubernetes guide's seccomp section.

## 3. Honour CODEX_HOME when detecting a Codex login

**What it changes.** `_codex_auth_path` in `omnigent/onboarding/ambient.py`
looked only at `~/.codex/auth.json`. A deployment that mounts the credential
elsewhere and sets `CODEX_HOME` was reported as having no Codex login, so
`detect_providers()` returned nothing and an agent spec naming the provider did
not resolve. The fix reads `CODEX_HOME` first, as the Codex CLI and the rest of
Omnigent already do.

**Fork files and commits.** Commit `f3d44b05f` on
`fix/codex-auth-home-for-managed-runners` (also under
`feat/kubernetes-sandbox-seccomp-profile`):
`omnigent/onboarding/ambient.py` (+14 / -3) and
`tests/onboarding/test_ambient.py` (+28, one new test).

**Scope.** +42 / -3 in 2 files. Risk: low. It changes behaviour only when
`CODEX_HOME` is set and differs from `~/.codex`.

**Still needed upstream.** Yes. Upstream `_codex_auth_path` still returns
`Path(os.path.expanduser("~")) / ".codex" / "auth.json"` (line 152 of
`omnigent/onboarding/ambient.py` at `30ba9c0ab`).

**What upstream needs to accept it.** Rebase: the source file merges, but
`tests/onboarding/test_ambient.py` conflicts. A bug issue with the reproduction
from the commit message (a runner Pod with the credential mounted and
`CODEX_HOME` set reports 0 providers). Check whether callers in upstream
`omnigent/onboarding/codex_auth_readiness.py` should use the same path. DCO
sign-off.

**Order.** Third. Independent of entry 2. It is a bug fix with one test, so it
is cheap to review.

## 4. Deployment-named Codex login source

**What it changes.** Adds the env var `OMNIGENT_CODEX_AUTH_HOME` to
`omnigent/inner/codex_executor.py`. In a managed sandbox the zygote replaces
the runner's environment, so by the time `_codex_home_config_source_from_env`
runs, `CODEX_HOME` already names the private per-session home.
`_resolve_codex_home_config_source` then treats it as a nested session and
falls back to `~/.codex`, which is empty in a container. `auth.json` is never
bridged and Codex starts at its sign-in prompt. The new variable names the real
login source and wins over both. Unset, nothing changes.

**Fork files and commits.** Commit `5fb055c88` on
`fix/codex-auth-home-for-managed-runners`:
`omnigent/inner/codex_executor.py` (+15) and
`tests/inner/test_codex_executor.py` (+50, two new tests).

**Scope.** +65 in 2 files. Risk: medium. It adds a public configuration
variable that upstream would have to support, and it sits on the credential
path.

**Still needed upstream.** Probably. Upstream
`_codex_home_config_source_from_env` and `_resolve_codex_home_config_source`
still resolve only from `CODEX_HOME` and `~/.codex`, and no upstream file
names an `OMNIGENT_CODEX_AUTH_HOME` variable. Upstream has since added
brokered Codex credentials through a trusted signer (`5fa3bebe3`, "feat(codex):
brokered auth via trusted signer (v6) (#6770)"), which may be the mechanism
maintainers prefer for centrally managed credentials. Whether it covers the
subscription-login case this commit fixes was not traced.

**What upstream needs to accept it.** An issue that states the failure and
asks whether an env var or the brokered-auth path is the right fix, before
writing the PR. A rebase: `omnigent/inner/codex_executor.py` and
`tests/inner/test_codex_executor.py` conflict, and upstream changed that file
heavily. Documentation of the variable. DCO sign-off.

**Order.** Fourth, after entry 3, because entry 3 is the smaller and less
contested half of the same Codex login problem.

## 5. Kubernetes sandbox launch guide

**What it changes.** Adds a guide that traces a `POST /v1/sessions` request
with `host_type: managed` to a running Runner Pod: config loading, provider
selection, the launch pipeline, the Job and Secret, the Pod spec (security
context, seccomp, the absent `hostUsers`, resources, credentials), readiness,
failure paths, teardown and cluster prerequisites. 4 mermaid diagrams. No code.

**Fork files and commits.** `docs/architecture/kubernetes-sandbox.md`, commit
`884063406` on `main`.

**Scope.** +718, one new file. Risk: low for the product. The real risk is
staleness. The guide was read at code equal to the fork point, and upstream
since changed `omnigent/onboarding/sandboxes/kubernetes.py` in 11 commits
(+423 / -93), `omnigent/server/managed_hosts.py` in 67 (+2,771 / -364) and
`deploy/kubernetes/overlays/sandbox-runners/` in 6 (+310 / -15). Commits that
touch its sections directly: `0c6d1055d` (wait for Job deletion before resume,
#8938), `4319b1bbf` (fail fast on init-container crash loops, #7043),
`2f32d474e` (tolerations, #6881), `779a380b2` (bounded HOME `emptyDir`, #6740)
and `c12a0562e` (agent-sandbox warm pool, #7712).

**What upstream needs to accept it.**

- Re-trace against upstream `main`, starting with the five commits above.
- If entry 2 has merged, rewrite section 6.2 to describe the configurable
  profile.
- Agree on a location. Upstream has no `docs/architecture/` directory. Its docs
  sit flat in `docs/`, and Kubernetes material lives in
  `deploy/kubernetes/README.md`.
- Rephrase the "no ADRs exist in this repository" bullet, which describes the
  fork's tree.
- DCO sign-off by a human author.

**Order.** Fifth, after entry 2, so the seccomp section describes the merged
behaviour.

## 6. Runner lifecycle guide

**What it changes.** Adds a guide that starts where entry 5 stops: runner boot
and tunnel connect, session init, `claude-sdk` and `codex-native` harness
launch, the turn stream, reconnects, resume, stream failures and teardown.
7 mermaid diagrams. No code.

**Fork files and commits.** `docs/architecture/runner-lifecycle.md`, commit
`4acf6d1c9` on `main`. It links to `kubernetes-sandbox.md`.

**Scope.** +827, one new file. Staleness risk is higher than entry 5, because
upstream changed `omnigent/runner/app.py` in 217 commits (+7,417 / -7,503) and
`omnigent/host/connect.py` in 176 (+4,735 / -774). A name check found 1 of 31
cited paths gone (`omnigent/codex_native.py`, moved by `54a947de7`
"refactor: group top-level omnigent modules into subpackages (140 → 45)
(#6721)") and 3 of 210 cited identifiers gone: `_ON_RUNNER_CONNECT_TIMEOUT_SEC`
(last changed by `4b4c73e30`, #9023), `_evaluate_agent_start_gate`
(`9f1aec84b`, #13743) and `_runner_drop_interrupted_turn` (`2337537ce`, #9076).

**What upstream needs to accept it.** A re-trace. Sections 5 and 7 must be cut
to links where upstream's `docs/network-resilience.md`,
`docs/tunnel-lifecycle-diagnostics.md` and
`docs/runner-recovery-measurement.md` already cover the same behaviour. Same
location decision and ADR bullet as entry 5. DCO sign-off by a human author.

**Order.** Sixth, after entry 5, because of the cross-link.

## 7. Session volume grants and managed-host session scope

**What it changes.** A five-commit series that lets the Kubernetes provider
mount one writable, session-owned PersistentVolumeClaim for selected built-in
agents, and restricts which sessions may use a managed host:

| Commit | Subject | Size |
| --- | --- | --- |
| `8255bc02d` | feat(sandboxes): carry trusted session identity into runner metadata | 9 files, +231 / -15, 7 new tests |
| `c6d6b6a83` | feat(kubernetes): resolve platform grants for session volumes | 9 files, +801 / -29, 10 new tests |
| `58ada1de8` | fix(kubernetes): read volume grants from a custom resource | 6 files, +162 / -30, 1 new test |
| `d3bacaae7` | fix(managed-hosts): preserve session volume identity during recovery | 11 files, +340, 7 new tests |
| `790fd23ed` | fix(managed-hosts): restrict attachments to the stored session family | 12 files, +405 / -6, 8 new tests |

- `8255bc02d` passes the stored conversation id through launch, replacement
  and wake, and stamps it as Job and Pod labels through an opt-in provider
  capability.
- `c6d6b6a83` and `58ada1de8` make the provider wait for an exact session and
  agent grant, read from a platform-owned custom resource, before it creates
  the host token Secret or the workload. The mount path stays
  deployment-owned.
- `d3bacaae7` stores the provisioning session and agent as an immutable pair on
  the managed host (a new Alembic migration) and uses it for replacement and
  wake.
- `790fd23ed` rejects attaching unrelated sessions or forks to such a host.

**Fork files and commits.** Branch `docs/omnigent-architecture-research`
(despite the name, it holds code). Main files:

- `omnigent/onboarding/sandboxes/kubernetes.py`,
  `omnigent/onboarding/sandboxes/kubernetes_volumes.py` (new),
  `omnigent/onboarding/sandboxes/types.py`,
  `omnigent/onboarding/sandboxes/base.py`
- `omnigent/server/managed_hosts.py`, `omnigent/stores/host_store.py`,
  `omnigent/db/db_models.py`,
  `omnigent/db/migrations/versions/gc1b2c3d4e5f_add_managed_host_session_scope.py`
  (new)
- `omnigent/server/routes/_sessions/orchestration.py`,
  `omnigent/server/routes/sessions/routes_core.py`,
  `omnigent/stores/conversation_store/sqlalchemy_store.py`
- `docs/extending/kubernetes-volume-grants.md` (new),
  `docs/extending/sandbox_providers.md`
- Tests include `tests/e2e/integrations/deploy/kubernetes/e2e_session_volumes.py`,
  `tests/server/integration/test_host_session_scope.py`,
  `tests/stores/test_host_session_scope.py` and
  `tests/db/test_migration_managed_host_scope.py`.

**Scope.** 27 files, +1,906 / -47, 33 new test functions plus an end-to-end
script for a real cluster. Risk: high. It touches the session API, the
database schema and the credential boundary.

**Still needed upstream.** Upstream has no `kubernetes_volumes.py` and no
session volume grant code. Upstream has added its own
`omnigent/server/agent_session_scope.py`, which restricts agent session
operations to their projects. It is a different mechanism, but a reviewer will
ask how the two relate.

**What upstream needs to accept it.**

- **Not activation-ready by its own account.** `c6d6b6a83` states that
  "platform admission, grant ownership and managed-session authorization
  remain required before activation", and `790fd23ed` that "runner-ID reuse
  and owner-wide credentials remain separate activation blockers". The admission
  policy and the grant custom resource live outside this repository.
- **Migration id collision.** The new migration uses revision `gc1b2c3d4e5f`
  with `down_revision` `gb1b2c3d4e5f`. Upstream already has
  `omnigent/db/migrations/versions/gc1b2c3d4e5f_add_hosts_deleted_at.py` with
  the same revision and parent, added by `cdb36c0a1` (#6488). The fork branch's
  base `4b38027ea` does not contain that commit. The migration needs a new id and a parent
  that is upstream's current head.
- **Rebase.** `git merge-tree` reports content conflicts in 10 files, among
  them `kubernetes.py`, `managed_hosts.py`, `db_models.py`, `host_store.py` and
  `orchestration.py`.
- **A design issue first**, covering the threat model in
  `docs/extending/kubernetes-volume-grants.md`, the custom resource schema and
  the relation to `agent_session_scope.py`. Then probably split it into two
  PRs: session identity and scope (`8255bc02d`, `d3bacaae7`, `790fd23ed`) and
  volume grants (`c6d6b6a83`, `58ada1de8`).
- DCO sign-off and fork reference removal.

**Order.** Last, and only after maintainers agree on the design in an issue.

## Not to send: codex-native app-server under os_env.sandbox

**What it was.** `3be5650e2` on `worktree-omni-sandbox-codex-spawn` wraps the
`codex app-server` process in the `os_env.sandbox` jail with the egress proxy,
mirroring `terminal.py`. It changes `omnigent/inner/codex_executor.py`
(+159 / -3) and adds `tests/inner/test_codex_executor_sandbox_wrap.py` (+385,
11 tests).

**Why not.** Upstream solved the same problem differently.
`omnigent/inner/codex_worker.py`, added by `5fa3bebe3` (#6770), prepares the
Codex worker launch through `create_exec_launcher`, the egress proxy and
`validate_harness_sandbox`, and `codex_executor.py` calls it through
`prepare_codex_worker`. The designs also disagree. The fork commit degrades to
an unwrapped launch with a warning when the jail cannot start. Upstream's
module is "fail-closed launch preparation", and `9f1aec84b` ("fix(sandbox):
refuse unenforceable harness policies (#13743)") made refusal the rule.
`codex_executor.py` also conflicts. The one detail the commit message calls
load-bearing, an explicit write grant on the private `CODEX_HOME`, is already
upstream: `prepare_codex_worker` calls
`with_additional_write_roots(policy, [codex_home])`. Nothing in this commit is
left to send.

## Send order

1. Entry 1, `deploy/README.md` links (docs, no issue).
2. Entry 2, seccomp profile (issue, then PR).
3. Entry 3, `CODEX_HOME` in login detection (bug issue, then PR).
4. Entry 4, `OMNIGENT_CODEX_AUTH_HOME` (issue asking which approach, then PR).
5. Entry 5, Kubernetes sandbox guide (after entry 2 merges).
6. Entry 6, runner lifecycle guide (after entry 5 merges).
7. Entry 7, session volumes (design issue, then one or two PRs).

Entries 2, 3 and 4 do not depend on each other and can be in review at the
same time. Each PR comes from its own branch cut from upstream `main`.

## Gaps no fork branch addresses

The guides' "Known gaps" sections list behaviour that no fork branch changes.
These are candidates to file upstream as issues, not contributions. Each was
checked against upstream `main` at `30ba9c0ab`.

| Gap | Source | Still present upstream? |
| --- | --- | --- |
| Runner hello frame's static `harnesses` list omits `codex-native` | `docs/architecture/runner-lifecycle.md` | Yes. `_send_hello` in `omnigent/runner/transports/ws_tunnel/serve.py` lists `claude-native`, `claude-sdk`, `codex`, `openai-agents`, `open-responses`, `pi`. Nothing calls `client_for_conversation`, the only path into `_routed_pinned_runner`, so the gap is latent. |
| Runner Pod requests no user namespace (`hostUsers` unset) | `docs/architecture/kubernetes-sandbox.md`, section 6.3 | Yes. No `hostUsers` or `host_users` under upstream `omnigent/` or `deploy/`. Entry 2 is the fork's chosen route to in-Pod user namespaces, through seccomp, not `hostUsers`. |
| Catch-up scan skips native harnesses | `docs/architecture/runner-lifecycle.md` | Yes. `_catch_up_scan` in `omnigent/runner/app.py` still says it skips native harnesses. Whether another path delivers those messages was not traced. |

## How this list was checked

- Branch discovery: `git ls-remote --heads` on both remotes. The 169 differing
  branches were fetched to local `refs/forkscan/*` and classified by author,
  tip date and whether each commit subject appears on `upstream/main`.
- Applicability: `git merge-tree --write-tree` of each code branch against
  `upstream/main` with the branch's own merge base, and per commit with
  `--merge-base=<sha>^`. None of the four code branches merges cleanly.
- Still needed: searches of an export of upstream `omnigent/` and `deploy/` for
  each change's key names (`seccomp_profile`, `localhostProfile`,
  `OMNIGENT_CODEX_AUTH_HOME`, `kubernetes_volumes`, `hostUsers`), and reads of
  the upstream functions each commit changes.
- Commit metadata: `git log -1 --format=%B` for `Signed-off-by`,
  `Co-Authored-By` and `Claude-Session` lines. Test counts are new
  `def test_` lines in each commit's diff under `tests/`.

## Limitations

- "Still needed upstream" rests on name searches and on reading the functions
  each commit changes. Upstream may fix the same symptom elsewhere under other
  names, as it did for `3be5650e2`. Entry 4 is the most exposed to this.
- The 45 upstream-authored branches without a subject match were not checked
  one by one. They are classed as upstream work by author and date, not by
  content.
- Upstream's open issues and pull requests were not searched. An upstream
  contributor may already be working on any of these changes.
- No fork commit was rebased or tested against upstream `main`. The conflict
  lists come from `git merge-tree`, and resolving them may surface more work.
- Upstream `main` moves daily. The counts above hold for `30ba9c0ab` only.
