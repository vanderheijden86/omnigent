# Upstream contributions: Kubernetes runner and sandbox path

This list names the changes this fork (`vanderheijden86/omnigent`) carries that
the upstream project (`omnigent-ai/omnigent`) could take, what each one needs
before upstream would accept it, and the order to send them in.

Evidence was gathered on 2026-12-19 from the fork's `main` at `4acf6d1c9` and
upstream `main` at `30ba9c0ab`, fetched the same day. Every fork commit cited
below resolves in this repository. Upstream commits resolve after
`git fetch https://github.com/omnigent-ai/omnigent.git main`.

## Contents

- [Summary](#summary)
- [What the fork carries](#what-the-fork-carries)
- [Requirements shared by every entry](#requirements-shared-by-every-entry)
- [1. Link the missing provider guides in deploy/README.md](#1-link-the-missing-provider-guides-in-deployreadmemd)
- [2. Kubernetes sandbox launch guide](#2-kubernetes-sandbox-launch-guide)
- [3. Runner lifecycle guide](#3-runner-lifecycle-guide)
- [Send order](#send-order)
- [Fixes the guides point to, not carried by the fork](#fixes-the-guides-point-to-not-carried-by-the-fork)
- [How this list was checked](#how-this-list-was-checked)
- [Limitations](#limitations)

## Summary

The fork carries three commits on top of upstream, and all three are
documentation. The Kubernetes sandbox provider, the Runner Pod security context
(including `seccompProfile: RuntimeDefault`) and the runner reconnect handling
are upstream code that the fork has not changed. They are therefore not
contributions. What the fork can send is:

| # | Change | Fork commit | Size | Risk | Send |
| --- | --- | --- | --- | --- | --- |
| 1 | Link the Kubernetes guide and the missing sandbox-provider guides in `deploy/README.md` | `10839ab84` | 2 lines changed | Very low | First |
| 2 | Kubernetes sandbox launch guide | `884063406` | 718 lines, new file | Low (docs), high staleness | Second |
| 3 | Runner lifecycle guide | `4acf6d1c9` | 827 lines, new file | Low (docs), high staleness | Third |

Entries 2 and 3 need a re-trace against upstream `main` before they go out,
because upstream is 5,913 commits ahead of the fork point. The
[last section](#fixes-the-guides-point-to-not-carried-by-the-fork) lists code
fixes that the guides' "Known gaps" sections suggest. The fork does not carry
them, so they are proposals, not contributions.

## What the fork carries

Command: `git merge-base HEAD upstream/main`, then
`git log 2e931d11e..HEAD`.

- Fork point: `2e931d11e` (2026-09-05, "fix(deps): bump cryptography,
  gitpython, h2, mlflow off live advisories (#6418)").
- Fork-only commits on `main`:

| Commit | Date | Subject | Files |
| --- | --- | --- | --- |
| `10839ab84` | 2026-12-18 | docs(deploy): link missing provider guides (#1) | `deploy/README.md` (+2 / -2) |
| `884063406` | 2026-12-19 | docs(architecture): add Kubernetes sandbox launch guide (#2) | `docs/architecture/kubernetes-sandbox.md` (+718) |
| `4acf6d1c9` | 2026-12-19 | docs(architecture): add runner lifecycle guide (#3) | `docs/architecture/runner-lifecycle.md` (+827) |

- `git diff --stat 2e931d11e HEAD` reports 3 files, 1,547 insertions and
  2 deletions. No file under `omnigent/`, `deploy/kubernetes/` or `tests/`
  differs from the fork point.
- The fork's other lane branches add nothing beyond this:
  `omnigent/omnigent-vsi` (`890d9db83`), `omnigent/omnigent-09c.1`
  (`84e36202b`) and `omnigent/omnigent-09c.2` (`c39a01503`) hold the
  pre-squash versions of the same three commits.

## Requirements shared by every entry

These come from upstream's `CONTRIBUTING.md` and
`.github/pull_request_template.md` at `30ba9c0ab`.

- **DCO sign-off with a real name.** Upstream's DCO check blocks merging on
  unsigned commits, and `CONTRIBUTING.md` states that pseudonymous
  contributions are not accepted. All three fork commits are authored by
  `omnigent-lanes-vanderheijden86[bot]` and carry no `Signed-off-by` line
  (`git log -1 --format=%B <sha> | grep -c Signed-off-by` returns 0 for each).
  Each change must be recommitted by a human author with `git commit -s`.
- **One branch per entry, cut from upstream `main`.** The fork commits sit on
  a base 5,913 commits behind upstream, so cherry-pick each one onto a fresh
  upstream branch rather than opening a PR from the fork's `main`.
- **No linked issue needed.** The PR template exempts the `Docs` change type
  from the "Related issue" requirement.
- **PR template filled in full**, including the Release notes choice (these
  are "No").
- **Fork-internal references removed.** The commit bodies cite fork Beads ids
  (`Refs: omnigent-vsi` and similar) and fork PR numbers (`#1` to `#3`), which
  mean nothing upstream.

## 1. Link the missing provider guides in deploy/README.md

**What it changes.** Two lines in `deploy/README.md`:

- The "Cloud Run / Kubernetes / other" row of the deployment table links
  `kubernetes/README.md`, which exists but is not linked from that row.
- The sentence "See the `modal`, `daytona`, `blaxel`, and `islo` guides for
  provider setup" gains the `boxlite`, `cwsandbox` and `openshell` guides.

**Fork files and commits.** `deploy/README.md`, commit `10839ab84`.

**Scope.** 2 lines changed, 0 added. Risk: very low, links only. Tests: none
apply. Verification is that every linked `README.md` exists.

**Still needed upstream.** Upstream `deploy/README.md` at `30ba9c0ab` still
has both gaps: line 135 reads "Cloud Run / Kubernetes / other" with no link,
and line 535 still lists only modal, daytona, blaxel and islo. The fork's
patch does not apply as is, because that file changed by 267 insertions and
14 deletions upstream since the fork point.

**What upstream needs to accept it.**

- Rewrite the patch against upstream's current file instead of cherry-picking.
- Extend the provider sentence to every sandbox-provider guide upstream now
  ships. Upstream's `deploy/` tree at `30ba9c0ab` also has `e2b`, `gensee`,
  `microsandbox` and `aws-lambda-microvm` provider guides that the fork's
  patch predates. A partial list repeats the defect it fixes.
- DCO sign-off and the PR template, as above.

**Order.** First. It is the smallest, needs no re-trace, and gives a
maintainer an easy first review of the contributor.

## 2. Kubernetes sandbox launch guide

**What it changes.** Adds a guide that traces a `POST /v1/sessions` request
with `host_type: managed` to a running Runner Pod: config loading, provider
selection, the background launch pipeline, the Job and Secret the launcher
creates, the Pod spec (security context, `RuntimeDefault` seccomp, the absent
`hostUsers`, resources, credentials), readiness, failure paths, teardown and
cluster prerequisites. It has 4 mermaid diagrams and a "Known gaps" section.
It changes no code.

**Fork files and commits.** `docs/architecture/kubernetes-sandbox.md`, commit
`884063406`.

**Scope.** 718 lines, one new file. Risk: low for the product, because it is
docs only. The real risk is a stale guide: a reader trusts a description that
no longer matches the code. Tests: none apply. The mermaid blocks must render.

**Drift since the guide was written.** The guide states it was read at
`10839ab8`, whose code equals the fork point. Upstream has since changed the
files it describes:

| File | Upstream commits since fork point | Lines changed |
| --- | --- | --- |
| `omnigent/onboarding/sandboxes/kubernetes.py` | 11 | +423 / -93 |
| `omnigent/onboarding/sandboxes/agent_sandbox.py` | 2 | +105 / -42 |
| `omnigent/server/managed_hosts.py` | 67 | +2,771 / -364 |
| `deploy/kubernetes/overlays/sandbox-runners/` | 6 | +310 / -15 |

Upstream commits that touch sections of the guide directly:

- `0c6d1055d` "fix: wait for Kubernetes Job deletion before resume (#8938)":
  section 9, teardown and resume.
- `4319b1bbf` "fix(sandbox): fail a Kubernetes launch fast when an init
  container crash-loops (#7043)": section 8, the failure table.
- `2f32d474e` "feat(sandbox): add tolerations support to the kubernetes
  provider (#6881)" and `779a380b2` "feat(kubernetes): bound the sandbox HOME
  emptyDir and forward ephemeral-storage (#6740)": sections 6.4 and 6.5.
- `c12a0562e` "feat(agent-sandbox): add native warm pool allocation (#7712)":
  section 9, the `agent_sandbox` variant.

A mechanical check found all 19 source paths the guide cites still present
upstream. Of the 170 identifiers it cites, none that exists in the fork's code
is missing from upstream's code. Names surviving does not mean behaviour
survived, so this check does not replace a re-trace.

**What upstream needs to accept it.**

- Re-trace every section against upstream `main` and update the "read at
  commit" line. Start with the five commits above.
- Agree on a location. Upstream has no `docs/architecture/` directory. Its
  docs sit flat in `docs/` (for example `docs/network-resilience.md`,
  `docs/tunnel-lifecycle-diagnostics.md`), and its Kubernetes material lives
  in `deploy/kubernetes/README.md`. A short question to the maintainers, or
  following the flat `docs/` naming, avoids a move request in review.
- Drop or rephrase the last "Known gaps" bullet, which says no ADRs exist in
  "this repository"; that describes the fork's tree, not a claim upstream
  needs.
- Check that the 4 mermaid diagrams render on GitHub.
- DCO sign-off and the PR template, as above.

**Order.** Second. Entry 3 links to this file, so this one must land first.

## 3. Runner lifecycle guide

**What it changes.** Adds a guide that starts where entry 2 stops: runner boot
and tunnel connect, session initialization on the server, harness launch for
`claude-sdk` and `codex-native`, a turn's event stream, reconnects, resumed
sessions, stream failures (including upstream fixes #6476 and #6497) and
teardown. It has 7 mermaid diagrams and a "Known gaps" section. It changes no
code.

**Fork files and commits.** `docs/architecture/runner-lifecycle.md`, commit
`4acf6d1c9`. It links to `kubernetes-sandbox.md` from entry 2.

**Scope.** 827 lines, one new file. Risk: low for the product. Staleness risk
is higher than entry 2, because the runner and tunnel code moves fastest:

| File | Upstream commits since fork point | Lines changed |
| --- | --- | --- |
| `omnigent/runner/app.py` | 217 | +7,417 / -7,503 |
| `omnigent/host/connect.py` | 176 | +4,735 / -774 |

Tests: none apply. The mermaid blocks must render.

**Drift found by a mechanical check.**

- 31 source paths cited. 1 is gone upstream: `omnigent/codex_native.py`,
  moved into `omnigent/harnesses/codex_native/` by `54a947de7`
  "refactor: group top-level omnigent modules into subpackages (#6721)".
- 210 identifiers cited. 3 of those that exist in the fork's code are absent
  from upstream's code. `git log -S` names the upstream commit that last changed
  each:
  - `_ON_RUNNER_CONNECT_TIMEOUT_SEC` (section 2): `4b4c73e30`
    "fix(runner): recover reconnecting session trees independently (#9023)".
  - `_evaluate_agent_start_gate` (section 3): `9f1aec84b` "fix(sandbox):
    refuse unenforceable harness policies (#13743)".
  - `_runner_drop_interrupted_turn` (section 7.3): `2337537ce`
    "fix(server): preserve idle child status on runner disconnect (#9076)".
- Upstream now documents parts of this ground itself:
  `docs/network-resilience.md`, `docs/tunnel-lifecycle-diagnostics.md` and
  `docs/runner-recovery-measurement.md`. Sections 5 (reconnects) and 7
  (stream failures) overlap them.

**What upstream needs to accept it.**

- Re-trace against upstream `main`, starting with the three commits above and
  the `omnigent/runner/app.py` history.
- Cut sections 5 and 7 down to links where upstream's resilience and tunnel
  docs already cover the behaviour. A guide that restates those docs creates
  two sources of truth.
- Same location decision as entry 2, and keep the link to entry 2's file
  correct after any move.
- Rephrase the "no ADRs in this repository" bullet, as in entry 2.
- Check that the 7 mermaid diagrams render on GitHub.
- DCO sign-off and the PR template, as above.

**Order.** Third, after entry 2 merges, because of the cross-link and because
review feedback on entry 2's structure applies here too.

## Send order

1. Entry 1, `deploy/README.md` links. No dependency.
2. Entry 2, Kubernetes sandbox guide. No code dependency. A maintainer answer
   on the docs location before sending saves a review round.
3. Entry 3, runner lifecycle guide. Depends on entry 2 being merged.

Each goes as its own PR from its own branch cut from upstream `main`.

## Fixes the guides point to, not carried by the fork

The "Known gaps" sections of entries 2 and 3 describe behaviour that a code
change could address. The fork carries none of these changes. They are listed
so that they are not mistaken for contributions, and as candidates to file
upstream as issues first, which `CONTRIBUTING.md` asks for larger changes.
Each was checked against upstream `main` at `30ba9c0ab`.

| Gap | Source in the fork | Still present upstream? |
| --- | --- | --- |
| Runner hello frame's static `harnesses` list omits `codex-native` | `docs/architecture/runner-lifecycle.md`, Known gaps | Yes. `_send_hello` in `omnigent/runner/transports/ws_tunnel/serve.py` lists `claude-native`, `claude-sdk`, `codex`, `openai-agents`, `open-responses`, `pi`. No code calls `client_for_conversation`, the only path into `_routed_pinned_runner` that enforces the list, so the gap is latent. |
| Runner Pod requests no user namespace (`hostUsers` unset) | `docs/architecture/kubernetes-sandbox.md`, section 6.3 | Yes. No `hostUsers` or `host_users` under upstream `omnigent/` or `deploy/`. |
| Catch-up scan skips native harnesses | `docs/architecture/runner-lifecycle.md`, Known gaps | Yes. `_catch_up_scan` in `omnigent/runner/app.py` still carries a comment that it skips native harnesses. Whether another path delivers those messages was not traced. |

The Runner Pod seccomp profile is not a gap: upstream sets
`seccompProfile.type: RuntimeDefault` in `build_job_manifest`
(`omnigent/onboarding/sandboxes/kubernetes.py`), and the sandbox namespace
enforces Pod Security `restricted`. A custom `Localhost` profile would be new
work, and nothing in the fork motivates it yet.

## How this list was checked

- Upstream reached: `git fetch upstream main` against
  `https://github.com/omnigent-ai/omnigent.git` succeeded on 2026-12-19.
- Fork delta: `git merge-base`, `git log` and `git diff --stat` from
  `2e931d11e` to `HEAD`, and to each `omnigent/*` lane branch on `origin`.
- Patch applicability: `git show upstream/main:deploy/README.md`, searched for
  the two lines entry 1 changes.
- Drift: `git rev-list --count` and `git diff --shortstat` from `2e931d11e` to
  `upstream/main` per file. Cited paths checked with `git cat-file -e
  upstream/main:<path>`. Cited identifiers extracted from the two guides,
  kept when `git grep -w` finds them in the fork's `omnigent/` or `deploy/`,
  then searched for in an export of upstream's `omnigent/` and `deploy/`.
- Upstream rules: `CONTRIBUTING.md` and `.github/pull_request_template.md` at
  `upstream/main`.

## Limitations

- The drift check matches names only. It cannot tell whether a function that
  kept its name changed its behaviour, so the size of the re-trace for entries
  2 and 3 is an estimate from commit and line counts.
- Upstream's open issues and pull requests were not searched. An upstream
  contributor may already be writing similar architecture docs or fixing a
  gap in the last table.
- The maintainers' preference for where architecture docs live is inferred
  from the layout of `docs/` and `deploy/kubernetes/`. It is not stated in
  `CONTRIBUTING.md`.
- Upstream `main` moves daily. The counts above hold for `30ba9c0ab` only.
