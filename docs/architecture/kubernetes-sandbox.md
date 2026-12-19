# Kubernetes sandbox: from session request to a running Runner Pod

This guide traces how a `POST /v1/sessions` request with `host_type: managed`
becomes a Kubernetes Pod that runs `omnigent host`, and how that host then
starts the session's runner. Every statement names the file and function it
describes. Paths are relative to the repository root, and the code was read at
commit `10839ab8` of `main`.

The guide describes current behaviour only. It changes no code.

## Contents

- [Scope and vocabulary](#scope-and-vocabulary)
- [End-to-end sequence](#end-to-end-sequence)
- [1. Configuration loads at server start](#1-configuration-loads-at-server-start)
- [2. Session API entry](#2-session-api-entry)
- [3. Provider selection](#3-provider-selection)
- [4. Background launch pipeline](#4-background-launch-pipeline)
- [5. Kubernetes objects the launcher creates](#5-kubernetes-objects-the-launcher-creates)
- [6. Pod spec](#6-pod-spec)
  - [6.1 Containers and commands](#61-containers-and-commands)
  - [6.2 Security context and seccomp](#62-security-context-and-seccomp)
  - [6.3 User namespaces](#63-user-namespaces)
  - [6.4 Resource requests and limits](#64-resource-requests-and-limits)
  - [6.5 Credentials, env and volumes](#65-credentials-env-and-volumes)
  - [6.6 Job lifecycle fields](#66-job-lifecycle-fields)
- [7. Readiness](#7-readiness)
- [8. Failure paths](#8-failure-paths)
- [9. Teardown, resume and the agent_sandbox variant](#9-teardown-resume-and-the-agent_sandbox-variant)
- [10. Cluster prerequisites](#10-cluster-prerequisites)
- [Known gaps](#known-gaps)

## Scope and vocabulary

| Term | Meaning | Source |
| --- | --- | --- |
| Managed host | A host the server provisions itself, as opposed to a host the user connects. | `omnigent/server/schemas.py`, `_SessionCreateRequestBase._check_managed_host_fields` |
| Sandbox launcher | The provider class that creates and deletes the sandbox. | `omnigent/onboarding/sandboxes/base.py`, `SandboxHostLauncher` |
| Runner Job | The `batch/v1` Job whose Pod runs `omnigent host`. | `omnigent/onboarding/sandboxes/kubernetes.py`, `build_job_manifest` |
| Launch token | A per-launch secret the host uses to authenticate its tunnel. | `omnigent/server/managed_hosts.py`, `_register_and_start_host` |

The model is "entrypoint as host": the container command is `omnigent host`, so
the server never execs into a running container and needs no `pods/exec` right
(module docstring of `omnigent/onboarding/sandboxes/kubernetes.py`).

The runner itself is not a separate Pod. The server sends a launch-runner frame
to the host (`omnigent/server/routes/_sessions/orchestration.py`,
`_bind_and_launch_managed_runner`, which calls `_launch_runner_on_host`). The
host process inside the Pod handles that frame in `HostProcess._handle_launch`
(`omnigent/host/connect.py`):

- It checks that the harness is configured only when the frame carries a
  harness (`frame.harness is not None`). A frame without one, from an older
  server or a session with no resolvable harness, skips the check.
- It then calls `HostProcess._spawn_runner_proc`, which starts the runner in
  one of two ways:
  - When `_ensure_zygote_started` returns a zygote, `zygote.fork_runner`
    forks the runner. The zygote is then the runner's OS parent, so the
    runner env sets `OMNIGENT_RUNNER_PARENT_PID` (`RUNNER_PARENT_PID_ENV_VAR`
    in `omnigent/runner/identity.py`) to the zygote pid.
  - When no zygote is available, or the fork raises `ZygoteUnavailable`, the
    host starts the runner directly with `Popen`, as its own child.

## End-to-end sequence

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant API as Session route
    participant BG as Launch task
    participant MH as managed_hosts
    participant K as KubernetesSandboxLauncher
    participant KA as Kubernetes API

    C->>API: POST /v1/sessions host_type managed
    API->>API: _schedule_managed_launch validates provider and repo
    API->>API: _publish_sandbox_status provisioning to stream and cache
    API->>BG: asyncio.create_task _run_managed_launch
    API-->>C: 201 Created with the session body
    BG->>MH: launch_managed_host
    MH->>K: prepare and provision reserve Job name
    MH->>MH: register_managed_host with raw token, store hashes it
    MH->>K: start_host
    K->>KA: create token Secret
    K->>KA: create Job
    K->>KA: poll Pod until phase Running
    K-->>MH: workspace path
    MH->>MH: _wait_for_host_online polls hosts table
    MH-->>BG: ManagedHostLaunch host_id and workspace
    BG->>BG: set_host_id, publish connecting
    alt runner launched on this replica
        BG->>BG: wait for runner tunnel, 30 s
        alt runner connected
            BG->>BG: tracker.finish, publish ready
        else timeout
            BG->>BG: tracker.fail, publish failed, return without ready
        end
    else no host connection or no runner_id
        BG->>BG: tracker.finish, publish ready
    end
```

The 201 response carries the session body only: `SessionResponse` for a JSON
create, `CreatedSessionResponse` for a multipart create
(`omnigent/server/schemas.py`). Launch progress is a separate channel. Each
stage goes through `_publish_sandbox_status`
(`omnigent/server/routes/_sessions/helpers.py`), which emits a
`session.sandbox_status` event (`SessionSandboxStatusEvent`) and updates the
cache that fills `SessionResponse.sandbox_status` on later session reads.

## 1. Configuration loads at server start

- The `server` command in `omnigent/cli.py` calls `parse_sandbox_config` on the
  `sandbox:` section of the server config, and turns a `ValueError` into a
  startup error. A malformed `sandbox:` section therefore stops the server
  rather than failing the first managed session.
- `create_app` in `omnigent/server/app.py` stores the result on
  `app.state.sandbox_config`, where the session routes read it.
- `parse_sandbox_config` in `omnigent/server/managed_hosts.py` accepts either a
  scalar `provider:` or a `providers:` list, and returns a
  `ManagedSandboxDeployment`.
- For `provider: kubernetes` (and `agent_sandbox`),
  `_parse_single_provider_sandbox_config` rejects unknown keys in
  `sandbox.kubernetes`. The allowed keys are `image`, `env`, `namespace`,
  `secret_name`, `service_account`, `node_selector`, `kubeconfig`,
  `in_cluster`, `resources`, `pvc_mounts`, `secret_mounts`,
  `pod_ready_timeout_s` and `runtime_class`. It then builds a factory with
  `_kubernetes_launcher_factory` and sets the token lifetime to
  `KUBERNETES_MANAGED_TOKEN_TTL_S` (7 days).
- `_kubernetes_launcher_factory` validates names and node-selector labels
  (`_validate_kubernetes_identifiers`) at parse time, and returns a closure
  that constructs `KubernetesSandboxLauncher`, or `AgentSandboxLauncher` when
  `agent_sandbox=True`. The closure imports the launcher lazily, so the
  `kubernetes` Python client is needed only at launch time.

## 2. Session API entry

- `create_session` in `omnigent/server/routes/sessions/routes_core.py` handles
  `POST /v1/sessions` (JSON and multipart bodies).
- Request validation happens first, in
  `_SessionCreateRequestBase._check_managed_host_fields`
  (`omnigent/server/schemas.py`): with `host_type: managed`, `host_id` must be
  absent, and `workspace`, when present, must parse as a repository URL with
  an optional `#<branch>` (`parse_repo_workspace` in
  `omnigent/server/managed_hosts.py`). `sandbox_provider` is rejected for any
  other host type.
- After the session row exists and the creator holds owner permission,
  `create_session` calls `_schedule_managed_launch` when
  `body.host_type == "managed"` and no runner is bound.
- `_schedule_managed_launch` (nested in the route registration function of
  `routes_core.py`) does the synchronous checks and returns at once:
  1. It raises `OmnigentError` (`INVALID_INPUT`) when `app.state` has no
     `sandbox_config`, `host_store` or `managed_launches`.
  2. It raises `INVALID_INPUT` when a named `sandbox_provider` is not offered
     (`ManagedSandboxDeployment.for_provider` returns `None`).
  3. It parses the repository workspace and stores the raw value as the
     session label `omnigent.sandbox.repo` (`MANAGED_REPO_LABEL_KEY`), so a
     later relaunch can clone again.
  4. It calls `ManagedLaunchTracker.begin`, publishes the `provisioning`
     stage with `_publish_sandbox_status`, and starts `_run_managed_launch`
     with `asyncio.create_task`.
- The create request therefore returns 201 before any Kubernetes object
  exists. The comment in `_schedule_managed_launch` gives the reason:
  provisioning takes tens of seconds and must not block the POST.
- The 201 body is the session (`SessionResponse` or `CreatedSessionResponse`
  in `omnigent/server/schemas.py`), built before `_schedule_managed_launch`
  runs. The `provisioning` stage is not part of that body. It reaches clients
  as a `session.sandbox_status` event and through the
  `SessionResponse.sandbox_status` field of later session reads
  (`_publish_sandbox_status` in `omnigent/server/routes/_sessions/helpers.py`).

## 3. Provider selection

- `ManagedSandboxDeployment.for_provider` (`omnigent/server/managed_hosts.py`)
  returns the default config when the request names no provider, the matching
  config when it names an offered one, and `None` otherwise.
- `ManagedSandboxDeployment.default` prefers the first config whose provider
  supports managed launch, and falls back to the first entry.
- `_select_provider_config` repeats the lookup inside the background launch
  and raises HTTP 400 when the provider is not configured.
- `launch_managed_host` then calls `entry.launcher_factory()`, which runs the
  closure from `_kubernetes_launcher_factory` and constructs the launcher. The
  constructor (`KubernetesSandboxLauncher.__init__`) only stores config. It
  creates no API client, so building a launcher never needs the cluster to be
  reachable.

## 4. Background launch pipeline

```mermaid
sequenceDiagram
    autonumber
    participant BG as _run_managed_launch
    participant PR as _provision_managed_sandbox
    participant MH as launch_managed_host
    participant RS as _register_and_start_host
    participant HS as HostStore
    participant BR as _bind_and_launch_managed_runner

    BG->>BG: resolve_managed_agent_label
    BG->>PR: provision
    PR->>MH: launch_managed_host
    MH->>MH: launcher.prepare then launcher.provision
    MH->>RS: register and start
    RS->>HS: register_managed_host with raw token and sandbox_id
    HS->>HS: hash_host_launch_token, store digest only
    RS->>RS: _start_sandbox_host calls start_host in a thread
    RS->>HS: _wait_for_host_online polls is_online
    RS-->>MH: workspace
    MH->>MH: construct ManagedHostLaunch host_id and workspace
    MH-->>PR: ManagedHostLaunch
    PR-->>BG: ManagedHostLaunch
    BG->>BR: bind host and launch runner
    BR->>BR: set_host_id, publish connecting
    opt host_registry has a connection for host_id
        BR->>BR: _launch_runner_on_host
        opt host reports harness not configured
            BR->>BR: tracker.fail, publish failed, return without ready
        end
    end
    alt runner_id returned and tunnel_registry set
        BR->>BR: _wait_for_managed_runner_tunnel
        alt runner connected
            BR->>BR: tracker.finish, publish ready
        else timeout
            BR->>BR: return after failure, no ready
        end
    else no runner wait
        BR->>BR: tracker.finish, publish ready
    end
```

`_register_and_start_host` returns the workspace path to `launch_managed_host`
(`omnigent/server/managed_hosts.py`), which builds
`ManagedHostLaunch(host_id=..., workspace=...)` and returns it to
`_provision_managed_sandbox`. `_run_managed_launch` receives that value from
`_provision_managed_sandbox`.

- `_run_managed_launch` (`omnigent/server/routes/_sessions/orchestration.py`)
  resolves the agent classifier with `resolve_managed_agent_label`, then calls
  `_provision_managed_sandbox` and `_bind_and_launch_managed_runner`.
- `_provision_managed_sandbox` (`omnigent/server/routes/_sessions/helpers.py`)
  calls `relaunch_managed_host` for an existing host row, or
  `launch_managed_host` for a new one. It passes an `_on_stage` callback that
  forwards launcher stages to `_publish_sandbox_status`.
- `launch_managed_host` (`omnigent/server/managed_hosts.py`) mints
  `host_id = uuid4().hex` and `host_name = managed-<first 8 hex>`, then runs
  `launcher.prepare` and `launcher.provision` in worker threads.
  - `KubernetesSandboxLauncher.prepare` only checks that the `kubernetes`
    package imports (`_ensure_sdk`).
  - `KubernetesSandboxLauncher.provision` creates nothing. It returns a name
    from `_new_pod_name`: `omnigent-<label, at most 40 chars>-<6 hex>`.
    Reserving the name first lets the server arm the token against it before
    the Job exists (docstring of `provision`).
- `_register_and_start_host` generates the token with
  `secrets.token_urlsafe(32)` and passes the raw token to
  `HostStore.register_managed_host` (`omnigent/stores/host_store.py`), with
  the provider, the sandbox id and an expiry of `now + token_ttl_s`.
  `register_managed_host` computes the digest itself with
  `hash_host_launch_token` and stores only the digest (its docstring: "hashed
  here, never stored"). The token is armed before the host process starts, so
  it resolves when the host first dials in.
- `_start_sandbox_host` calls `launcher.start_host` in a thread. Because
  `KubernetesSandboxLauncher.capabilities` sets
  `classifies_runner_by_agent=True`, the agent name is passed through.
- `_register_and_start_host` then awaits `_wait_for_host_online`
  (section 7).
- `_bind_and_launch_managed_runner` writes the host and workspace to the
  session with `conversation_store.set_host_id` and publishes `connecting`.
  The runner steps after that are conditional:
  - It sends the launch-runner frame with `_launch_runner_on_host` only when
    `host_registry` is set and holds a connection for the host id.
  - It waits for the runner tunnel with `_wait_for_managed_runner_tunnel` only
    when that launch returned a `runner_id` and `tunnel_registry` is set.
  - When a condition is false, it skips the step and still calls
    `ManagedLaunchTracker.finish` and publishes `ready`.
  - When the tunnel wait times out, `_wait_for_managed_runner_tunnel` calls
    `tracker.fail` and publishes `failed`. `_bind_and_launch_managed_runner`
    then tears down a first-launch sandbox and returns. It does not call
    `tracker.finish` and does not publish `ready`.
  - Section 7 describes what `ready` does and does not prove.

## 5. Kubernetes objects the launcher creates

`KubernetesSandboxLauncher.start_host`
(`omnigent/onboarding/sandboxes/kubernetes.py`) does the following, in order:

1. Resolves namespace, image, literal env and service account:
   - `_resolve_namespace`: config, then `OMNIGENT_KUBERNETES_NAMESPACE`, then
     `omnigent-sandboxes`.
   - `_resolve_image`: config, then `OMNIGENT_KUBERNETES_HOST_IMAGE`, then
     `DEFAULT_HOST_IMAGE` from `omnigent/onboarding/sandboxes/base.py`.
   - `_resolve_service_account`: config, then
     `OMNIGENT_KUBERNETES_SERVICE_ACCOUNT`, then `omnigent-runner`.
   - `_resolve_secret`: config, then `OMNIGENT_KUBERNETES_SECRET`, else none.
   - Environment-variable overrides of names pass through
     `_validate_k8s_name_env`, because they skip the config parser.
2. Computes the workspace as `/home/omnigent/workspace`, plus `/<repo_name>`
   when a repository is cloned, and calls `on_stage("starting")`.
3. Builds the Job manifest with `build_job_manifest` (section 6).
4. Creates the token Secret `<job>-token` with `create_namespaced_secret`,
   from `build_token_secret_manifest`. The Secret is created before the Job so
   the Pod's `secretKeyRef` resolves at once (comment in `start_host`).
5. Creates the Job through `_create_workload`, which calls
   `BatchV1Api.create_namespaced_job`. `AgentSandboxLauncher` overrides this
   seam (section 9).
6. Waits with `_wait_for_pod_running` (section 7).
7. Closes the API client in a `finally` block (`_close_clients`) and returns
   the workspace path.

`_load_clients` builds an isolated `kubernetes.client.Configuration`. It
tries in-cluster ServiceAccount config first and falls back to a kubeconfig
(`sandbox.kubernetes.kubeconfig`, then `OMNIGENT_KUBERNETES_KUBECONFIG`),
unless `in_cluster` forces one source.

Every created object carries the labels `app.kubernetes.io/managed-by:
omnigent` and `omnigent.ai/role: sandbox-host` (`build_job_manifest`,
`build_token_secret_manifest`). The Job and its Pod template also carry
`omnigent.ai/agent: <agent>` when the agent name is a valid label value
(`_is_valid_label_value`). An invalid name is logged and left off, never
rewritten.

## 6. Pod spec

All fields below come from `build_job_manifest` in
`omnigent/onboarding/sandboxes/kubernetes.py` unless the text names another
function. The function is pure (no I/O), and its docstring names it the
primary unit-test surface for the security and lifecycle decisions.

### 6.1 Containers and commands

| Container | Name constant | Command | Purpose |
| --- | --- | --- | --- |
| Init | `_INIT_CONTAINER_NAME` = `workspace-prep` | `_render_workspace_prep_command` | `mkdir` the workspace, optionally wire the GitHub credential broker and `git clone`, optionally write injected host config |
| Main | `_CONTAINER_NAME` = `host` | `_render_host_command` | `exec python3 -c <reaper> omnigent host --server <url>` |

- Both containers use the same image and `workingDir: /home/omnigent`
  (`_HOME_DIR`), and share the `home` `emptyDir` volume.
- The clone uses `git clone [--branch <b> --single-branch] -- <url> <dir>`.
  Before it, the init script runs `configure_clone_credentials` from
  `omnigent/git_credential_github.py`, followed by `|| true`
  (`_render_workspace_prep_command`). The `|| true` only keeps a non-zero
  exit of that Python step from ending the `set -e` script. It does not
  select the credential. `configure_clone_credentials` decides that:
  - No launch token in the env: it returns `False` and installs nothing.
  - The ownership probe (`_fetch`) succeeds and reports `connected: false`:
    it installs nothing, so the image's shared `GIT_TOKEN` helper stays in
    place. This confirmed-disconnected case is the only shared-token fallback.
  - The owner is connected, or the probe is inconclusive (timeout, non-200,
    bad JSON): it calls `_install_broker_helper` and returns `True`.
  - The install is best effort. `_install_broker_helper` runs two
    `git config --global` commands through `_git_config`: one clears the
    `credential.https://github.com.helper` chain, one adds the broker.
    `_git_config` uses `check=False` and suppresses `OSError` and
    `SubprocessError`, so a failed command is ignored and the function still
    returns `True`.
  - The intended result is that the broker is the only github.com helper, so
    the clone authenticates as the owner or fails visibly. If either git
    command fails, the image's shared `GIT_TOKEN` helper can stay in the
    chain and answer the clone. The guide cannot rule out that fallback from
    the code.
- The main container runs `_REAPER_SRC` as PID 1. It starts `omnigent host`
  as a child, forwards SIGTERM and SIGINT, reaps orphans, and exits with the
  child's status.
- No liveness or readiness probe is defined. The `build_job_manifest`
  docstring explains that the reaper propagates the host's exit status, and
  that a `pgrep` probe would match the reaper's own argv.

### 6.2 Security context and seccomp

Pod-level `securityContext`:

| Field | Value | Note |
| --- | --- | --- |
| `runAsNonRoot` | `true` | |
| `runAsUser` / `runAsGroup` | `1000660000` (`_RUN_AS_UID`, `_RUN_AS_GID`) | The `sandbox` user of the host image. The constant's comment requires the uid to exist in the image's `/etc/passwd`. |
| `fsGroup` | `1000660000` | Makes the `home` `emptyDir` group-writable. |
| `fsGroupChangePolicy` | `OnRootMismatch` | |
| `seccompProfile.type` | `RuntimeDefault` | The container runtime's default seccomp profile. No custom profile is shipped for the Pod. |

Container-level `securityContext` (both containers):
`allowPrivilegeEscalation: false` and `capabilities.drop: [ALL]`.

Other Pod fields that limit privilege:

- `automountServiceAccountToken: false`, so code in the Pod gets no API token.
- `serviceAccountName` is the resolved, intentionally powerless account
  (`_DEFAULT_SERVICE_ACCOUNT` = `omnigent-runner`).
- The root filesystem stays writable. The module docstring gives the reason:
  the host writes `/tmp` and `~/.omnigent`.
- `runtimeClassName` is set only when `sandbox.kubernetes.runtime_class` is
  configured, for example a Kata Containers or gVisor `RuntimeClass`. When it
  is unset, the key is absent and the cluster default runtime applies.

The `build_job_manifest` docstring states that this context satisfies Pod
Security "restricted". The sandbox namespace in
`deploy/kubernetes/overlays/sandbox-runners/namespace-sandboxes.yaml` enforces
that level with `pod-security.kubernetes.io/enforce: restricted`.

### 6.3 User namespaces

`build_job_manifest` sets no `hostUsers` field in the Pod spec, and no
manifest under `deploy/kubernetes/` sets it either (search of the tree at
`10839ab8`). The launcher therefore does not request a Pod user namespace.

Inference, not traced in this repository: Kubernetes treats an absent
`hostUsers` as `true`, so the Pod shares the node's user namespace unless the
cluster changes that default. Isolation on this path comes from the non-root
uid, the dropped capabilities, `RuntimeDefault` seccomp and, when configured,
`runtimeClassName`.

The user namespaces in `omnigent/inner/bwrap_sandbox.py` belong to the
in-process tool sandbox, a separate layer that this guide does not cover.

### 6.4 Resource requests and limits

`_resolve_pod_resources` merges `sandbox.kubernetes.resources` over these
defaults:

| | CPU | Memory | Constant |
| --- | --- | --- | --- |
| Request | `500m` | `1Gi` | `_SANDBOX_CPU_REQUEST`, `_SANDBOX_MEMORY_REQUEST` |
| Limit | `2` | `4Gi` | `_SANDBOX_CPU_LIMIT`, `_SANDBOX_MEMORY_LIMIT` |

- Each tier (`requests`, `limits`) and field (`cpu`, `memory`) is optional. An
  omitted field keeps its default.
- `_parse_kubernetes_resources` in `omnigent/server/managed_hosts.py`
  validates the block shape at config parse time.
- `build_job_manifest` gives the same `resources` mapping to the init
  container and the main container.
- The comment above the constants explains the sizing: a low request keeps the
  Pod schedulable on small nodes, and the limit caps a runaway runner at the
  same 2 vCPU / 4 GiB ceiling as the other launchers.

### 6.5 Credentials, env and volumes

| Item | How it reaches the Pod | Source |
| --- | --- | --- |
| Launch token | Env `OMNIGENT_HOST_TOKEN` from `secretKeyRef` to `<job>-token`. The init container gets it only when a repository is cloned. | `build_job_manifest`, `build_token_secret_manifest` |
| Host id and name | Literal env (`HOST_ID_ENV_VAR`, `HOST_NAME_ENV_VAR`) | `build_job_manifest` |
| `HOME`, `IS_SANDBOX=1` | Literal env | `build_job_manifest` |
| Harness credentials, `GIT_TOKEN` | `envFrom` the pre-created Secret `sandbox.kubernetes.secret_name`, on both containers | `build_job_manifest`, `_resolve_secret` |
| Operator env passthrough | Literal env copied from the server process | `_resolve_sandbox_env` |
| `OMNIGENT_CONFIG_HOME` | Copied to the init container too. Must resolve under `/home/omnigent` when `host_config` is set, or `build_job_manifest` raises `ValueError`. | `build_job_manifest` |
| PVC mounts | `persistentVolumeClaim` volumes `pvc-<i>`, host container only, read-only unless opted out | `build_job_manifest`, `_parse_kubernetes_pvc_mounts` |
| Secret mounts | `secret` volumes `secret-<i>`, host container only, `optional: false`, mode `0440` | `build_job_manifest`, `_parse_kubernetes_secret_mounts` |
| Node placement | `nodeSelector` defaults to `kubernetes.io/arch: amd64`. An operator entry for that key overrides it. | `build_job_manifest` |

`_resolve_sandbox_env` refuses three kinds of passthrough name with a
`ClickException`:

- a reserved name (`_RESERVED_ENV_NAMES`)
- a name with a credential-like segment such as `TOKEN` or `KEY`
  (`_env_name_is_sensitive`)
- a name that is not set in the server environment

### 6.6 Job lifecycle fields

| Field | Value | Constant | Effect |
| --- | --- | --- | --- |
| `restartPolicy` | `OnFailure` | | The kubelet restarts a crashed container in the same Pod. |
| `backoffLimit` | `6` | `_JOB_BACKOFF_LIMIT` | Shared by init and main container restarts. |
| `activeDeadlineSeconds` | `604800` (7 days) | `_JOB_ACTIVE_DEADLINE_S` | Hard lifetime of the Job. The 7-day token TTL has the same length but only ends authentication. |
| `ttlSecondsAfterFinished` | `86400` (24 h) | `_JOB_TTL_SECONDS_AFTER_FINISHED` | Cluster GC of a Job that finished without `terminate`. |

Check of the arithmetic: 7 × 24 × 3600 = 604,800 s, and 24 × 3600 = 86,400 s.

## 7. Readiness

Two kinds of readiness apply, and they are not the same:

- **Host registration readiness** ends `launch_managed_host`. It needs the Pod
  to reach `Running` (gate 1) and the host to register over its tunnel
  (gate 2). Both gates always run, and a failure of either fails the launch.
- **Session readiness** is the `ready` stage that
  `_bind_and_launch_managed_runner`
  (`omnigent/server/routes/_sessions/orchestration.py`) publishes after the
  host is bound to the session. The runner launch and the runner-tunnel wait
  (gate 3) are conditional, so `ready` does not always mean a runner is
  connected.

```mermaid
sequenceDiagram
    autonumber
    participant K as start_host
    participant KA as Kubernetes API
    participant MH as _wait_for_host_online
    participant HS as HostStore
    participant BR as _bind_and_launch_managed_runner
    participant TR as TunnelRegistry

    loop every 2 s, deadline pod_ready_timeout, default 90 s
        opt no Pod name yet, at start or after a 404
            K->>KA: list pods job-name equals Job
        end
        K->>KA: read_namespaced_pod, 10 s request timeout
        K->>K: check _terminal_failure, phase, _fatal_waiting_reason
    end
    K-->>MH: Pod Running
    loop every 1 s until 120 s
        MH->>HS: is_online host_id
    end
    MH-->>BR: host registered
    alt runner launched and tunnel_registry set
        BR->>TR: wait_for_runner runner_id, 30 s
        alt runner connected
            TR-->>BR: runner
            BR->>BR: tracker.finish, publish ready
        else timeout
            TR-->>BR: None
            BR->>BR: tracker.fail, publish failed, return without ready
        end
    else no runner wait
        BR->>BR: tracker.finish, publish ready
    end
```

1. **Pod running.** `_wait_for_pod_running`
   (`omnigent/onboarding/sandboxes/kubernetes.py`) polls every
   `_POD_READY_POLL_S` (2 s) against a deadline from
   `_resolve_pod_ready_timeout_s`: `sandbox.kubernetes.pod_ready_timeout_s`,
   then `OMNIGENT_K8S_POD_READY_TIMEOUT_S`, then `_POD_READY_TIMEOUT_S`
   (90 s).
   - Pod discovery runs while no Pod name is known: on the first iteration,
     and again after `read_namespaced_pod` returns 404 (the Job may have
     replaced the Pod). `_find_job_pod` lists by label `job-name=<job>`,
     skips Pods with a deletion timestamp and prefers a `Running` Pod.
   - Phase `Running` means every init container succeeded and the host
     container started (docstring of `_wait_for_pod_running`).
   - Each API call carries a 10 s client timeout
     (`_POD_READY_REQUEST_TIMEOUT_S`). That bounds one call, not the whole
     wait. The loop checks the deadline only between calls, so a call that
     starts just before the deadline can end after it. On a failure,
     `_pod_failure_message` makes up to two more bounded calls (events and
     log tail). The real wait can therefore exceed the configured budget.
2. **Host online.** `_wait_for_host_online` in
   `omnigent/server/managed_hosts.py` polls `HostStore.is_online` every
   `_ONLINE_POLL_INTERVAL_S` (1 s) for `MANAGED_HOST_ONLINE_TIMEOUT_S`
   (120 s). `HostStore.is_online` (`omnigent/stores/host_store.py`) requires
   `status="online"` and a fresh last-seen time.
3. **Runner connected (conditional).** `_bind_and_launch_managed_runner`
   sends the launch frame only when `host_registry` holds a connection for
   the host id, and waits only when that launch returned a `runner_id` and
   `tunnel_registry` is set. Then `_wait_for_managed_runner_tunnel`
   (`omnigent/server/routes/_sessions/helpers.py`) waits
   `_HOST_RELAUNCH_RUNNER_CONNECT_TIMEOUT_S` (30 s, defined in
   `omnigent/server/routes/_sessions/common.py`). The two outcomes differ:
   - Runner connected: the function calls `tracker.finish` and publishes
     `ready`.
   - Timeout: `_wait_for_managed_runner_tunnel` calls `tracker.fail` and
     publishes `failed`. The function tears down a first-launch sandbox with
     `terminate_managed_host` and returns without `ready`.

   If the host connection is not in this replica's `host_registry`, no runner
   is launched here and no wait runs. The function still calls
   `tracker.finish` and publishes `ready`.

A message POST that arrives during the launch waits on the tracker entry in
`_await_settled_managed_launch` (`helpers.py`) for
`MANAGED_LAUNCH_RENDEZVOUS_TIMEOUT_S`, which is
`MANAGED_HOST_ONLINE_TIMEOUT_S + 120` = 240 s.

The progress stages the client sees come from `_publish_sandbox_status`:
`provisioning` (`_schedule_managed_launch`), `cloning` and `starting`
(launcher `on_stage`; the Kubernetes launcher emits only `starting`),
`connecting` and `ready` (`_bind_and_launch_managed_runner`), or `failed`.

## 8. Failure paths

```mermaid
sequenceDiagram
    autonumber
    participant K as start_host
    participant RS as _register_and_start_host
    participant MH as terminate_managed_host
    participant PR as _provision_managed_sandbox
    participant T as ManagedLaunchTracker

    K->>K: _wait_for_pod_running raises ClickException
    K->>K: _best_effort_delete Job and token Secret
    K-->>RS: ClickException
    RS->>MH: best-effort terminate, then delete host row
    RS-->>PR: HTTPException via launch_managed_host, original detail or 502 wrapper
    PR->>T: fail session_id with detail
    PR->>PR: publish failed with detail
```

Synchronous failures, returned on the create POST:

| Condition | Result | Source |
| --- | --- | --- |
| No `sandbox:` config | `INVALID_INPUT` | `_schedule_managed_launch` |
| Named provider not offered | `INVALID_INPUT` | `_schedule_managed_launch` |
| Malformed repository URL | Request validation error | `_check_managed_host_fields`, `parse_repo_workspace` |

Failures in the background launch end in `ManagedLaunchTracker.fail` and a
`failed` status, through `_provision_managed_sandbox` or
`_bind_and_launch_managed_runner`:

| Stage | Condition | Detection | Message source |
| --- | --- | --- | --- |
| Prepare | `kubernetes` package missing | `_ensure_sdk` | `ClickException`, wrapped as HTTP 502 by `launch_managed_host` |
| Client | No in-cluster config and no kubeconfig | `_load_clients` | `ClickException` |
| Config | Bad env passthrough or name override | `_resolve_sandbox_env`, `_validate_k8s_name_env` | `ClickException` |
| Create | API error on Secret or Job create | `start_host` | `_format_api_error`; a 403 adds a pointer to the `sandbox-runners` overlay |
| Create | Network or timeout error | `start_host` | `timed out creating Kubernetes job ...` |
| Pod | No child Pod before the deadline | `_wait_for_pod_running` | `did not create a child pod within ...` |
| Pod | 401 or 403 while listing or reading the Pod | `_find_job_pod`, `_wait_for_pod_running` | `_format_api_error` |
| Pod | Pod `status.phase` is `Failed` | `_terminal_failure` | Init or host exit code, with the container log tail |
| Pod | Host container in `CrashLoopBackOff` | `_terminal_failure` | Restart count, with the log tail |
| Pod | `InvalidImageName`, `CreateContainerConfigError`, `RunContainerError` | `_fatal_waiting_reason` | Waiting reason and message |
| Pod | Pod not `Running` at the deadline | `_wait_for_pod_running` | Last phase, plus `_current_wait_reason` such as `ImagePullBackOff` or `Unschedulable` |
| Pod | Pod deleted (404) | `_wait_for_pod_running` | Rediscovers the Pod. Fails only at the deadline. |
| Host | Host not online within 120 s | `_wait_for_host_online` | HTTP 502 naming `/tmp/omnigent-host.log` |
| Bind | Session deleted during provisioning | `_bind_and_launch_managed_runner` | Sandbox torn down |
| Runner | Host reports harness not configured | `_bind_and_launch_managed_runner` | Fresh sandbox torn down |
| Runner | Runner tunnel not connected in 30 s | `_wait_for_managed_runner_tunnel` | `managed runner did not connect after launch` |

Design choices visible in the code:

- `_FATAL_WAITING_REASONS` leaves out `ImagePull*` and `Unschedulable` on
  purpose. The kubelet retries image pulls, and cluster autoscalers scale up
  while Pods wait. These cases fail only at the deadline (constant comment in
  `kubernetes.py`).
- `_terminal_failure` reads only the Pod's own status: its phase and its
  container states. It never reads the Job. A code comment there says that
  phase `Failed` means the Job used up its `backoffLimit`, but the function
  cannot verify that, because Job status is not read. A Pod can reach
  `Failed` for other reasons. The guide therefore treats `Failed` only as
  "the Pod failed".
- `_terminal_failure` does not treat one non-zero exit as terminal, because
  `OnFailure` restarts the container. It runs before the `Running` check,
  since a crash-looping Pod stays in phase `Running`.
- `_pod_failure_message` appends recent Pod events (`_recent_events`), the
  last 20 log lines of the failed container (`_pod_log_tail`, capped at 1,500
  characters) and a `kubectl describe` hint. Each lookup is best effort.

Cleanup on failure:

- Inside `start_host`, any create or wait failure calls `_best_effort_delete`,
  which tries to delete the Job (foreground propagation) and the token Secret.
  It logs a warning on an API or network error instead of raising.
- `_register_and_start_host` (`omnigent/server/managed_hosts.py`) catches any
  exception after the token is armed:
  - First launch: it calls `terminate_managed_host`. That function calls
    `_terminate_sandbox_best_effort` for each sandbox id, then deletes the
    host row with `HostStore.delete_host`, which revokes the token.
  - Relaunch: it calls `_terminate_sandbox_best_effort` for the new sandbox,
    then `HostStore.revoke_launch_token`, and keeps the host row.
  - Sandbox teardown is best effort in both cases.
    `_terminate_sandbox_best_effort` logs a warning and returns `False` when
    no launcher matches the recorded provider, or when `launcher.terminate`
    raises. The host row step still runs, so a Job can keep running after a
    failed launch until its `activeDeadlineSeconds` (7 days) ends it.
  - An `HTTPException` is re-raised unchanged and keeps its own detail, for
    example the `_wait_for_host_online` timeout message. Any other exception
    is wrapped as HTTP 502 `managed sandbox host startup failed: <message>`.
- `_provision_managed_sandbox` turns an `HTTPException` or any other exception
  into `tracker.fail` and a `failed` status, because the background task has
  no caller to raise to.

## 9. Teardown, resume and the agent_sandbox variant

- `KubernetesSandboxLauncher.terminate` deletes the Job (foreground
  propagation), a bare Pod with the same name left by the older launcher (a
  `TODO(v0.29)` marks it for removal), and the token Secret. Each delete runs
  independently through `_delete_with_retry`: 404 counts as success, transient
  network errors get 3 attempts (`_DELETE_MAX_ATTEMPTS`) 1 s apart, and other
  API errors raise after the remaining deletes run.
- `KubernetesSandboxLauncher.resume` calls `terminate`, so the wake path can
  call `start_host` again with the same sandbox id and a new token. Operator
  PVCs are not touched (docstring of `resume`).
- `AgentSandboxLauncher` (`omnigent/onboarding/sandboxes/agent_sandbox.py`)
  reuses the same Pod spec, but `_create_workload` wraps it in an
  `agents.x-k8s.io` `Sandbox` resource instead of a Job. Its module docstring
  describes `spec.shutdownTime` as an inactivity deadline that `keep_alive`
  pushes forward while a runner tunnel is live
  (`omnigent/server/managed_host_keepalive.py`). The provider name is
  `agent_sandbox` and it reads the same `sandbox.kubernetes` block
  (`_parse_single_provider_sandbox_config`).

## 10. Cluster prerequisites

From `deploy/kubernetes/overlays/sandbox-runners/`:

- `namespace-sandboxes.yaml` creates `omnigent-sandboxes` with Pod Security
  `restricted` set for enforce, warn and audit.
- `role.yaml` grants the server ServiceAccount, in that namespace:
  `jobs` create/get/delete, `sandboxes` (agents.x-k8s.io)
  create/get/patch/delete, `pods` create/list/get/delete, `pods/log` get,
  `secrets` create/delete, `events` list. These match the calls in
  `start_host`, `_find_job_pod`, `_pod_log_tail`, `_recent_events`,
  `terminate` and `AgentSandboxLauncher`.
- `_format_api_error` names this overlay in its 403 hint.

## Known gaps

- **User namespaces are not configured** (section 6.3). A guide reader who
  expects `hostUsers: false` should know that the launcher does not set it.
- **No Kubernetes readiness probe.** Host registration readiness is the host
  registering over its tunnel (`_wait_for_host_online`), not a probe
  (`build_job_manifest` docstring). Session readiness (`ready`) is published
  by `_bind_and_launch_managed_runner` after the host is bound. The runner
  tunnel wait runs only when this replica launched a runner (section 7), so
  `ready` alone does not prove a connected runner.
- **Server shutdown during a launch** can leave a Pod running (docstring of
  `_run_managed_launch`). Two separate limits apply. The launch token stops
  authenticating at `token_expires_at`: `HostStore.resolve_launch_token`
  (`omnigent/stores/host_store.py`) returns `None` for an expired token. That
  stops the host from reconnecting, but it does not stop the Pod. Termination
  comes from the Job's `activeDeadlineSeconds`, which `build_job_manifest`
  writes into the Job spec (7 days by default).
- **Out of scope:** the host's tunnel protocol (`omnigent/host/connect.py`),
  the in-process tool sandboxes (`omnigent/inner/bwrap_sandbox.py`,
  `omnigent/inner/_seccomp.py`) and the inactive-sandbox reaper
  (`omnigent/server/managed_sandbox_reaper.py`).
- No ADRs exist in this repository (`docs/adr/` is absent at `10839ab8`), so
  this guide cites code and docstrings only.
