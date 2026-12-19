# Runner lifecycle: harness launch, stream, reconnect and teardown

This guide starts where [`kubernetes-sandbox.md`](kubernetes-sandbox.md)
stops: the Runner Pod is ready, `omnigent host` runs inside it, and the host
has started a runner process for the session. It traces what the runner does
next. It covers how the runner starts a `claude-sdk` or `codex-native` harness,
how events travel from the harness to the server and the browser, how the
tunnel recovers from drops, how a session resumes, how stream failures surface
(including the fixes in #6476 and #6497), and how the runner is torn down.

Every statement names the file and function it describes. Paths are relative
to the repository root, and the code was read at commit `88406340` of `main`.
Line numbers are left out on purpose because they move. Search for the
function name instead.

The guide describes current behaviour only. It changes no code.

## Contents

- [Scope and vocabulary](#scope-and-vocabulary)
- [Process and connection map](#process-and-connection-map)
- [1. Runner boot and tunnel connect](#1-runner-boot-and-tunnel-connect)
- [2. Server accepts the tunnel and initializes sessions](#2-server-accepts-the-tunnel-and-initializes-sessions)
- [3. Harness launch](#3-harness-launch)
  - [3.1 claude-sdk](#31-claude-sdk)
  - [3.2 codex-native](#32-codex-native)
- [4. A turn: runner and server stream](#4-a-turn-runner-and-server-stream)
- [5. Reconnects](#5-reconnects)
- [6. Resumed sessions](#6-resumed-sessions)
- [7. Stream failures](#7-stream-failures)
  - [7.1 Harness stream error with cause and pane, #6476](#71-harness-stream-error-with-cause-and-pane-6476)
  - [7.2 codex-native launch preparation off the loop, #6497](#72-codex-native-launch-preparation-off-the-loop-6497)
  - [7.3 Other failure surfaces](#73-other-failure-surfaces)
- [8. Teardown](#8-teardown)
- [Known gaps](#known-gaps)

## Scope and vocabulary

| Term | Meaning | Source |
| --- | --- | --- |
| Runner | The per-session process the host starts. It serves a FastAPI app over an outbound WebSocket. | `omnigent/runner/_entry.py`, `main` and `_run_tunnel_from_env` |
| Runner tunnel | The WebSocket from the runner to `/v1/runners/{runner_id}/tunnel` on the server. The server sends HTTP requests to the runner through it. | `omnigent/runner/transports/ws_tunnel/serve.py`, `serve_tunnel`; `omnigent/server/routes/runner_tunnel.py`, `tunnel` |
| Tunnel transport | The server's `httpx` transport that turns one HTTP request into request, response-head, body and end frames on the tunnel. | `omnigent/runner/transports/ws_tunnel/transport.py`, module docstring |
| Harness subprocess | A per-conversation child of the runner that serves the harness app on a Unix socket. | `omnigent/runtime/harnesses/process_manager.py`, `HarnessProcessManager`; `omnigent/runtime/harnesses/_runner.py`, `main` |
| Relay | The server task that reads the runner's `GET /v1/sessions/{id}/stream` and republishes each event to the session's subscribers. | `omnigent/server/routes/_sessions/orchestration.py`, `_ensure_runner_relay` and `_relay_runner_stream` |
| Native harness | A harness that drives a vendor TUI in a terminal (for example `codex-native`). Its output comes from a forwarder, not from the harness HTTP stream. | `omnigent/inner/codex_native_executor.py`, `CodexNativeExecutor.supports_streaming` |

The host side of the runner (spawn, zygote fork, `host.runner_exited`) is
described in `kubernetes-sandbox.md` and in `omnigent/host/connect.py`. This
guide refers to it only where the runner lifecycle depends on it.

## Process and connection map

```mermaid
graph TB
    subgraph Server["Omnigent server"]
        RT["runner_tunnel.tunnel"]
        REG["TunnelRegistry"]
        RELAY["_relay_runner_stream"]
        SS["session_stream pub-sub"]
    end
    subgraph Pod["Runner Pod"]
        HOST["omnigent host - HostProcess"]
        subgraph RunnerProc["Runner process"]
            ST["serve_tunnel"]
            APP["create_runner_app FastAPI"]
            PM["HarnessProcessManager"]
        end
        HS["Harness subprocess - _runner.main"]
        TUI["codex app-server and TUI - native only"]
    end
    Browser["Web client"]

    HOST -->|"spawns"| RunnerProc
    ST -->|"outbound WebSocket"| RT
    RT --> REG
    REG -->|"request frames"| ST
    ST -->|"dispatch_via_asgi"| APP
    APP --> PM
    PM -->|"Unix socket HTTP"| HS
    APP -->|"native launch"| TUI
    RELAY -->|"GET stream through tunnel"| REG
    RELAY --> SS
    SS --> Browser

    style Server fill:#4682b41f
    style Pod fill:#3cb3711f
    style RunnerProc fill:#80808020
```

## 1. Runner boot and tunnel connect

Code paths: `omnigent/runner/_entry.py` (`main`, `_run_tunnel_from_env`,
`create_app`), `omnigent/runner/transports/ws_tunnel/serve.py`
(`serve_tunnel`, `_serve_tunnel_once`, `_send_hello`, `_handle_tunnel_frame`).

- `main` calls `asyncio.run(_run_tunnel_from_env())`.
- `_run_tunnel_from_env` does these steps in order:
  - It sets a bounded default thread pool (`_runner_threadpool_max_workers`,
    8 workers by default, `OMNIGENT_RUNNER_THREADPOOL_MAX_WORKERS` overrides).
  - It reads `RUNNER_SERVER_URL` (`_server_url_from_env`), builds the auth
    token factory (`_make_auth_token_factory`), reads the tunnel binding
    token (`_runner_tunnel_binding_token_from_env`) and the parent pid
    (`_runner_parent_pid_from_env`), and gets the runner id
    (`get_stable_runner_id` in `omnigent/runner/identity.py`).
  - It builds the app with `create_app`, which creates one
    `HarnessProcessManager` and passes it to `create_runner_app`
    (`omnigent/runner/app.py`). It then enters the app lifespan by hand.
  - It starts the loopback direct-attach listener on POSIX
    (`omnigent/runner/direct_attach.py`). A failure there is logged and the
    runner stays relay-only.
  - It starts `serve_tunnel` as a task, plus a signal wait task, an idle
    monitor (`_run_inactivity_monitor`) when `runner.idle_timeout_s` is above 0
    (default 3600 s, `_load_runner_idle_timeout_s_from_config`), and a
    parent-death thread (`_run_parent_death_killer`) when a parent pid is set.
- `serve_tunnel` passes three callbacks from the app into the tunnel:
  `on_reconnect=app.state.catch_up_scan`,
  `on_graceful_shutdown=app.state.drain_session_streams` and
  `on_activity=_mark_activity`.
- `_serve_tunnel_once` opens the WebSocket with `websockets.connect`. It sends
  the binding token in the `RUNNER_TUNNEL_TOKEN_HEADER` header and sets
  `ping_interval` 30 s and `ping_timeout` 90 s
  (`TUNNEL_KEEPALIVE_PING_INTERVAL_S`, `TUNNEL_KEEPALIVE_PING_TIMEOUT_S` in
  `omnigent/runner/transports/ws_tunnel/limits.py`).
- After the upgrade, `_send_hello` sends a `HelloFrame` with
  `frame_protocol_version=1`, the runner version and a static `harnesses`
  list. That list names `claude-sdk` but not `codex-native`. The server
  stores the hello on the registry session (`TunnelRegistry.register`). Two
  router paths treat it differently (`omnigent/runner/routing.py`):
  - `RunnerRouter.client_for_conversation` calls `_routed_pinned_runner`,
    which checks the list with `_runner_supports_harness` and raises
    `RUNNER_CAPABILITY_MISMATCH` for a harness the runner did not advertise.
    At `88406340` only `tests/runner/test_routing.py` calls
    `client_for_conversation`. No caller exists under `omnigent/`.
  - `RunnerRouter.client_for_session_resources` checks only that the bound
    runner has a registered tunnel. It never reads the harness list. The
    production server paths use this method: `_on_runner_connect` in
    `omnigent/server/app.py`, `_get_runner_client_impl` and
    `_get_runner_client_for_resource_access_impl` in
    `omnigent/server/routes/_sessions/helpers.py`. So a `codex-native` session
    reaches its runner although the hello omits `codex-native`.
- `_handle_tunnel_frame` answers `PingFrame` with `PongFrame`. It runs each
  `RequestFrame` as its own task through `dispatch_via_asgi`, cancels a task
  on `RequestCancelFrame`, and opens tunneled WebSocket channels on
  `WSOpenFrame`. Only non-ping frames count as activity for the idle monitor.

## 2. Server accepts the tunnel and initializes sessions

Code paths: `omnigent/server/routes/runner_tunnel.py` (`tunnel`, `_ping_loop`,
`_receive_loop`), `omnigent/runner/transports/ws_tunnel/registry.py`
(`TunnelRegistry.register`, `deregister`), `omnigent/server/app.py`
(`_on_runner_connect`, `_resolve_managed_runner_owner`),
`omnigent/server/runner_session_init.py` (`RunnerSessionInitializer`).

```mermaid
sequenceDiagram
    autonumber
    participant R as Runner serve_tunnel
    participant T as runner_tunnel.tunnel
    participant G as TunnelRegistry
    participant A as app._on_runner_connect
    participant I as RunnerSessionInitializer
    participant RA as Runner app POST v1 sessions

    R->>T: WebSocket upgrade with binding token
    T->>T: check token and runner_id, resolve owner
    T-->>R: accept
    R->>T: HelloFrame protocol 1
    T->>G: register newest wins
    T->>T: start sender, ping and receive loops
    T->>A: on_runner_connect within 30 s
    A->>A: touch_runner_liveness
    loop each session bound to this runner
        A->>I: initialize, HTTPX timeout 10 s not enforced by the tunnel
        I->>RA: POST v1 sessions through the tunnel
        RA-->>I: 201 after harness spawn and native launch
        A->>A: _ensure_runner_relay and clear runner_disconnected
    end
```

- Before it accepts the upgrade, `tunnel` checks the binding token
  (`_expected_runner_id_from_headers`). A token for another runner id, or a
  missing token on a non-loopback peer, closes with 4004
  (`RUNNER_ID_MISMATCH_CLOSE_CODE`). A managed-sandbox runner has no user
  bearer, so the owner comes from `_resolve_managed_runner_owner` in
  `omnigent/server/app.py`, which reads the owner of the session bound to that
  runner id.
- A first frame that is not a hello closes with 4001. A protocol major other
  than `SUPPORTED_FRAME_PROTOCOL_MAJOR` (1) closes with 4002. The runner
  treats 4001, 4002, 4004 and 4500 as fatal (`_FATAL_SERVER_CLOSE_CODES` in
  `serve.py`) and raises instead of retrying.
- `TunnelRegistry.register` is newest-wins. A second tunnel for the same
  runner id aborts the old session's in-flight requests with
  `ConnectionError` and retires its writer with close code 4000.
- `tunnel` runs `_sender_loop`, `_ping_loop` and `_receive_loop`. Each tick
  of `_ping_loop` (every `PING_INTERVAL_S` = 30 s) closes the socket with 4003
  after 3 missed intervals (`PING_MISS_THRESHOLD`). Otherwise it stamps
  `session_live_state.touch_runner_liveness` and
  `managed_host_keepalive.touch` and sends a ping.
- `_on_runner_connect` runs with a 30 s cap (`_ON_RUNNER_CONNECT_TIMEOUT_SEC`).
  For every conversation from `list_conversations_by_runner_id`, it does the
  following:
  - It calls `runner_session_initializer.initialize`, which posts the
    session-init payload to the runner's `POST /v1/sessions`. The runner
    answers HTTP 201 (`_initialize_session` in `omnigent/runner/app.py`). The
    initializer keys its task on the tunnel generation (`id(connection)`), so
    one tunnel initializes a session once.
  - The call passes `timeout=10.0` to HTTPX, but the client sends it through
    `WSTunnelTransport` (`RunnerRouter._client_for_runner`). That transport
    reads no timeout from the request. It waits on `state.head_future` and
    `state.body_queue.get()` without a deadline
    (`WSTunnelTransport.handle_async_request`,
    `_TunneledByteStream.__aiter__` in
    `omnigent/runner/transports/ws_tunnel/transport.py`). The deadline that
    does apply is the `asyncio.wait_for` of 30 s around the whole
    `on_runner_connect` callback. When it fires, the callback is cancelled
    and the sessions after the slow one are not initialized on that connect.
  - It calls `_ensure_runner_relay` to start or reuse the relay (section 4).
  - It warms routing catalogs (`prefetch_session_routing_catalogs`), resyncs
    the pending elicitation count, and calls
    `_publish_runner_recovered_status(..., require_disconnect_code=True)`.
    That clears a `runner_disconnected` failure only. A real task failure
    stays.
  - It replaces a cached `failed` sandbox status with `ready`, because a
    connected runner proves the sandbox is live.

## 3. Harness launch

Code paths: `omnigent/runner/app.py` (`create_session`, `_initialize_session`),
`omnigent/runtime/harnesses/process_manager.py`
(`HarnessProcessManager.get_client`, `_spawn_harness_process`,
`_resolve_module_path`), `omnigent/runtime/harnesses/_runner.py` (`main`),
`omnigent/harness_plugins.py` (`harness_modules`).

- `create_session` (runner `POST /v1/sessions`) deduplicates concurrent
  requests per `(session_id, agent_id, sub_agent_name)` in
  `_session_init_tasks`, and shields the shared task with `asyncio.shield`.
- `_initialize_session` resolves the agent spec and takes the harness name
  from `spec.executor.config["harness"]` or `spec.executor.type`, normalized
  by `canonicalize_harness`. It then runs the agent-start policy gate
  (`_evaluate_agent_start_gate`, a deny or ask returns 403) and builds the
  spawn env (`_build_spawn_env_from_spec`, then `_resolve_native_spawn_env`
  as a fallback).
- Every harness, native or not, gets a subprocess through
  `process_manager.get_client(session_id, harness_name, env=spawn_env)`. A
  `RuntimeError` returns 503 `harness_spawn_failed`.
- `get_client` spawns lazily under a per-conversation spawn lock. It
  resolves the module with `_resolve_module_path`, which reads
  `_HARNESS_MODULES` (built by `harness_modules()` in
  `omnigent/harness_plugins.py`). It waits up to 30 s for the socket to bind
  (`_SPAWN_READY_TIMEOUT_S`). It respawns when the cached process has exited.
- `_spawn_harness_process` forks from the harness zygote when one is
  available. Otherwise, or after a `ZygoteHarnessUnavailable`, it runs
  `python -P -m omnigent.runtime.harnesses._runner`.
- `_runner.main` loads the module's `create_app()`, arms
  `PR_SET_PDEATHSIG` (`_set_pdeathsig`, skipped for zygote-forked children)
  and a parent watchdog thread (`_start_parent_watchdog`), and serves the app
  with uvicorn on the Unix socket (`_HardExitServer`).
- The harness app is a `HarnessApp` (`omnigent/runtime/harnesses/_scaffold.py`)
  with `/health` and a `/v1` router. Its `POST /v1/sessions/{id}/events`
  returns `text/event-stream` and emits heartbeats
  (`HarnessApp` class docstring). Executor-based harnesses wrap an
  `Executor` in `ExecutorAdapter`
  (`omnigent/runtime/harnesses/_executor_adapter.py`).

### 3.1 claude-sdk

Code paths: `omnigent/inner/claude_sdk_harness.py` (`create_app`,
`_build_claude_sdk_executor`), `omnigent/inner/claude_sdk_executor.py`
(`ClaudeSDKExecutor`).

- `harness_modules()` maps `claude-sdk` (alias `claude`) to
  `omnigent.inner.claude_sdk_harness`.
- `create_app` builds an `ExecutorAdapter` around a `ClaudeSDKExecutor`. The
  executor reads its config from `HARNESS_CLAUDE_SDK_*` env vars set in the
  spawn env (module docstring of `claude_sdk_harness.py`): model, gateway,
  Databricks profile, cwd, permission mode (default `auto`), OS env and retry
  policy.
- The executor keeps one live `ClaudeSDKClient` per session key in
  `self._clients`. It creates the client on the first turn; that client starts
  the Claude CLI. It tees CLI stderr so a connect timeout carries the stderr
  tail.
- `run_turn` passes `resume_session=session_key in self._clients` to
  `_build_prompt`. A live client gets the trailing run of consecutive user
  messages, every user message after the last non-user message
  (`_extract_trailing_user_content`). The runner can batch several buffered
  messages into one continuation turn, so that run can hold more than one
  message. Text messages are joined with blank lines. When any message in the
  run carries attachments, the whole run becomes one list of Anthropic
  content blocks. A fresh client replays the prior history in the first
  prompt (section 6).
- `claude-sdk` streams: its events flow back as the SSE response of the
  harness `POST /events` call (section 4).
- `claude-sdk` has no runner terminal. `_initialize_session` creates a REPL
  terminal instead (`_auto_create_repl_terminal`) for non-native harnesses
  with a spec and no sub-agent name.

### 3.2 codex-native

Code paths: `omnigent/inner/codex_native_harness.py` (`create_app`),
`omnigent/inner/codex_native_executor.py` (`CodexNativeExecutor`),
`omnigent/runner/app.py` (`_initialize_session`, the `codex-native` branch
with `_codex_pre_launch` and `_codex_build_context`),
`omnigent/runner/native/orchestration.py` (`_launch_native_terminal`,
`_launch_codex`, `_auto_create_codex_terminal`,
`_codex_discover_thread_and_forward`, `_codex_forward_known_thread`).

```mermaid
sequenceDiagram
    autonumber
    participant S as Server initializer
    participant A as Runner _initialize_session
    participant P as HarnessProcessManager
    participant N as _launch_native_terminal
    participant C as _auto_create_codex_terminal
    participant X as codex app-server and TUI

    S->>A: POST v1 sessions
    A->>P: get_client codex-native
    P-->>A: harness subprocess with CodexNativeExecutor
    A->>N: launch with _codex_pre_launch
    N->>N: skip when the terminal exists or arrives by transfer
    N->>C: _launch_codex
    C->>C: _codex_native_launch_config
    C->>C: asyncio.to_thread build_codex_native_server
    C->>X: app_server.start
    C->>X: launch_auxiliary_terminal for the TUI
    C->>C: start forwarder task
    C-->>N: terminal view
    N-->>A: True
    A-->>S: 201
```

- `harness_modules()` maps `codex-native` to
  `omnigent.inner.codex_native_harness`, whose `create_app` wraps a
  `CodexNativeExecutor` in an `ExecutorAdapter`.
- The harness subprocess alone does not start Codex. `_initialize_session`
  finds `native_coding_agent_for_harness(harness_name)` and calls
  `_launch_native_terminal` with the `codex` lock map,
  `pre_launch=_codex_pre_launch` and `build_context=_codex_build_context`.
- `_codex_pre_launch` asks `_codex_session_needs_runner_terminal` and
  `_codex_native_terminal_arrives_via_transfer`. A terminal that arrives by
  transfer skips the launch.
- `_launch_native_terminal` takes the per-session lock, returns early when
  the terminal exists, publishes a terminal-pending event, and runs the
  provider's `auto_create_terminal` hook (`_launch_codex`). An exception is
  logged and published as a terminal start error
  (`_publish_native_terminal_start_error`) unless `reraise` is set.
- `_launch_codex` returns the terminal view from
  `_auto_create_codex_terminal`, but `_launch_native_terminal` discards it.
  It returns a Boolean to `_initialize_session`: `True` when the terminal
  exists or was created, and `False` when the launch was skipped or failed.
  It returns `None` for a harness with no launch adapter.
  `_initialize_session` copies that value into `terminal_ready` for
  `claude-native` only, then answers 201.
- `_auto_create_codex_terminal` computes the launch config
  (`_codex_native_launch_config`) and reaps stale Codex processes for the
  bridge dir. It builds the app-server with
  `await asyncio.to_thread(build_codex_native_server, ...)` (section 7.2),
  starts it, and registers the Codex TUI with
  `resource_registry.launch_auxiliary_terminal`. Then it starts the
  transcript forwarder.
- A fresh session starts with no thread id, and the TUI creates the thread.
  `_codex_discover_thread_and_forward` adopts that thread, persists the
  bridge state and runs the forwarder for the session's lifetime. A session
  with a known thread uses `_codex_forward_known_thread` (section 6).
- `CodexNativeExecutor.supports_streaming` returns `False`: the forwarder
  publishes the turn output, not the harness SSE. `run_turn` waits up to
  60 s for bridge state, then sends `turn/start` (or `turn/steer` through
  `enqueue_session_message`) to the app-server under `_inject_lock`.

## 4. A turn: runner and server stream

Code paths: server `omnigent/server/routes/_sessions/orchestration.py`
(`_ensure_runner_relay`, `_ensure_runner_relay_ready_impl`,
`_relay_runner_stream`, `_relay_runner_stream_once`); runner
`omnigent/runner/app.py` (`stream_session`, `_publish_event`,
`post_session_events`, `_run_turn_bg`, `_stream_message_to_harness`,
`proxy_stream`, `_on_proxy_stream_end`).

```mermaid
sequenceDiagram
    autonumber
    participant B as Web client
    participant SV as Server relay
    participant RA as Runner app
    participant H as Harness subprocess
    participant F as Codex forwarder

    SV->>RA: GET v1 sessions id stream
    RA-->>SV: session.heartbeat
    SV->>SV: ready set
    SV->>RA: POST v1 sessions id events
    RA->>RA: _run_turn_bg task
    RA->>H: POST v1 sessions id events streaming
    alt claude-sdk
        H-->>RA: SSE response events
        RA->>RA: _publish_event to the session queue
    else codex-native
        H-->>RA: one terminal event
        F->>RA: publish_event for transcript items
    end
    RA-->>SV: data events from the queue
    SV->>SV: persist items and session_stream.publish
    SV-->>B: session events
    RA->>RA: _on_proxy_stream_end
```

- The runner stream has no replay buffer. Before the server forwards an
  input event, `_ensure_runner_relay_ready_impl` starts the relay and waits
  up to 5 s (`_RUNNER_RELAY_READY_TIMEOUT_S` in `omnigent/server/routes/_sessions/common.py`) for
  the first heartbeat. A timeout raises `OmnigentError` with
  `RUNNER_UNAVAILABLE`.
- `_ensure_runner_relay` keeps one relay per session in `_runner_relay_tasks`.
  It reuses a healthy relay for the same runner id. It cancels and replaces
  a relay bound to another runner id.
- Runner side, `stream_session` reads `_session_event_queues[session_id]`. It
  sends a heartbeat at once and then every 15 s while idle
  (`_SESSION_STREAM_HEARTBEAT_S`). A `None` sentinel ends the stream with
  `data: [DONE]`. When the client disconnects during a yield, the event goes
  back on the queue.
- Server side, `_relay_runner_stream_once` passes
  `httpx.Timeout(connect=5.0, read=45.0)` to the stream call. The code comment
  calls the read value three missed heartbeats. The request goes through
  `WSTunnelTransport`, which applies no HTTPX timeout (section 2). A silent
  stream on a live tunnel therefore does not raise after 45 s, and the relay
  keeps waiting. The relay ends on `[DONE]`, or when the tunnel closes:
  `TunnelRegistry.deregister` aborts every open request with
  `ConnectionError` (`_abort_request_state`), and the relay turns that into
  `_RelayTransportLost` (section 5). The relay consumes heartbeats without
  forwarding them. It
  republishes `session.status` through `_publish_status`, persists items, and
  publishes everything else to `session_stream`. `[DONE]` ends the relay
  cleanly.
- `_run_turn_bg` calls `_run_turn_bg_setup_and_stream`, which calls
  `_stream_message_to_harness`. That function gets the harness client
  (`manager.get_client`) and returns a `StreamingResponse` over
  `proxy_stream`.
- `proxy_stream` opens `client.stream("POST", "/v1/sessions/{conv_id}/events",
  timeout=None)` on the harness socket. A non-200 status publishes
  `response.failed` with `source: harness`. Otherwise it parses SSE frames,
  dispatches local tool calls, and publishes events with `_publish_event`.
- `_on_proxy_stream_end` ends the turn: it pops `_active_turns`, releases
  turn markers and publishes the final status. It ignores a call whose
  `owner_response_id` is no longer the live response.

## 5. Reconnects

Code paths: runner `omnigent/runner/transports/ws_tunnel/serve.py`
(`serve_tunnel`), `omnigent/runner/app.py` (`_catch_up_scan`); server
`omnigent/server/routes/runner_tunnel.py` (`tunnel`), `omnigent/server/app.py`
(`_on_runner_disconnect`, `_mark_disconnected_runner_failed`,
`_on_runner_connect`), `omnigent/server/routes/_sessions/orchestration.py`
(`RUNNER_DISCONNECT_GRACE_S`, `_relay_runner_stream`).

```mermaid
sequenceDiagram
    autonumber
    participant R as Runner serve_tunnel
    participant T as Server tunnel route
    participant D as _on_runner_disconnect
    participant L as Relay supervisor
    participant C as _on_runner_connect

    R--xT: tunnel drops
    T->>T: deregister runner
    T->>D: on_runner_disconnect
    D->>D: invalidate_runner and clear liveness
    D->>D: start 10 s grace timer
    L->>L: transport lost, retry every 0.5 s
    R->>R: backoff 0.5 s doubling to 10 s with jitter
    R->>R: catch_up_scan before reconnect
    R->>T: new upgrade and hello
    T->>C: on_runner_connect
    C->>C: initialize sessions and _ensure_runner_relay
    D->>D: grace ends, live tunnel found, no failure
```

Runner side, in `serve_tunnel`:

- The loop retries forever. The backoff starts at 0.5 s
  (`_INITIAL_RECONNECT_DELAY_S`), doubles to a 10 s cap
  (`_MAX_RECONNECT_DELAY_S`), and gets ±50 % jitter.
- Close codes 1001 and 1012, and an HTTP 502 on upgrade, count as routine
  ingress recycles (`_TUNNEL_RECYCLE_CLOSE_CODES`,
  `_TUNNEL_RECYCLE_HTTP_STATUSES`). They reset the delay to the minimum.
- A wake from system suspend (`watch_for_resume` in `_serve_tunnel_once`)
  aborts the socket and forces a prompt reconnect.
- HTTP 401 and 403 invalidate the token and retry. A runner that never
  connected gives up after 3 rejections
  (`_HTTP_AUTH_REJECTION_FATAL_ATTEMPTS`). A runner that connected before
  keeps retrying with escalating backoff. Login-page redirects follow the
  same rule (`_LOGIN_REDIRECT_FATAL_ATTEMPTS`).
- After the first successful connect, each loop iteration refreshes the token
  (`_refresh_auth_token`) and calls `on_reconnect` (`_catch_up_scan`). The
  scan runs before the next connect attempt.

`_catch_up_scan` (runner `app.py`):

- It calls `resource_registry.resync_session_statuses()` so native sessions
  re-assert their status to a server that may have restarted.
- It retries stranded sub-agent wakes (`_retry_stranded_wakes`).
- For each non-native session in `_session_histories`, it pages
  `GET /v1/sessions/{id}/items` after the last known item id. When the newest
  item is a user message and no turn is active, it starts a catch-up turn
  (`turn-catchup-{id}`). Native harnesses are skipped.

Server side:

- When the tunnel ends, `tunnel` deregisters the runner and calls
  `_on_runner_disconnect`. When a newer tunnel already holds that runner id,
  the callback does nothing (newest-wins). Otherwise it calls
  `runner_session_initializer.invalidate_runner` and
  `session_live_state.clear_runner_liveness`, then schedules
  `_mark_disconnected_runner_failed`.
- `_mark_disconnected_runner_failed` waits `RUNNER_DISCONNECT_GRACE_S`
  (10 s). It stops when the server is shutting down or the runner has
  re-registered. Otherwise it calls `_mark_runner_sessions_offline` with
  `runner_disconnected`, which fails only the interrupted turns.
- Each open relay rides out the same window. `_relay_runner_stream` catches
  `_RelayTransportLost` (raised on `httpx.HTTPError` or `ConnectionError`) and
  retries every 0.5 s (`_RELAY_RETRY_INTERVAL_S`) until the 10 s deadline. An
  attempt that streamed longer than the grace gets a fresh window.
- On reconnect, `_on_runner_connect` (section 2) initializes the sessions
  again, restarts the relays, and clears a stale `runner_disconnected`
  status.

## 6. Resumed sessions

"Resume" means three different things in this code. The table separates
them.

| Case | What survives | Code path |
| --- | --- | --- |
| Tunnel drop, runner process alive | Runner memory, harness subprocesses, terminals. | Section 5: `serve_tunnel`, `_catch_up_scan`, `_on_runner_connect` |
| Server restart, runner alive | Runner memory. The server loses its status cache. | `_catch_up_scan` calls `resync_session_statuses`. `_mark_disconnected_runner_failed` and `_relay_runner_stream` skip the failure while `shutdown_state.server_shutting_down()` is true (`omnigent/server/shutdown_state.py`). |
| New runner for an existing session (sandbox wake, relaunch) | Only server-side state: items, labels, `external_session_id`. | `_on_runner_connect` and `_initialize_session` on the new runner, then the harness-specific paths below. |

New runner, `claude-sdk`:

- History load. `_initialize_session` loads the server items with
  `_load_history_as_input` and stores them in `_session_histories`. Native
  harnesses skip the load and get an empty list.
  `_run_turn_bg_setup_and_stream` loads the history only when no entry
  exists yet.
- Compaction. `_convert_raw_items_to_input` starts from the last `compaction`
  item. It uses that item's `compacted_messages`. When they are absent, it
  uses a generated user and assistant pair that carries the summary. Only
  the items after the compaction follow.
- Attachments. Items are stored before attachment resolution, so
  `_load_history_as_input` resolves `file_id` blocks with
  `_resolve_forwarded_message_content`.
- Recovery turn. A turn can be left incomplete when the history ends in a
  user message, a `function_call` or a `function_call_output`. Then
  `_initialize_session` starts a recovery turn (task `turn-recover-{id}`) and
  answers 201 with status `running`. It skips this step when another turn is
  active, or when the init envelope sets `suppress_recovery_turn`.
- Suppression flag. The server sets `suppress_recovery_turn` when it is
  about to forward the triggering message itself
  (`omnigent/server/routes/sessions/routes_events.py` calls
  with `suppress_recovery_turn=True`). Otherwise the recovery turn and the
  forward would handle the same message twice, or drop it (code comment
  above `_suppress_recovery`). `_on_runner_connect` uses the default
  `False`, so a reconnect can start a recovery turn.
- First prompt. The new harness subprocess has an empty `self._clients`, so
  the first turn runs with `resume_session=False`
  (`ClaudeSDKExecutor._build_prompt`). With at most one user message it sends
  only the latest user content. Otherwise it sends a `Conversation so far:`
  block with role labels, then the latest message. Prior image and file
  attachments stay structured `image` and `document` blocks
  (`_render_prior_content_blocks`), and text blocks are merged
  (`_coalesce_text_blocks`). The prompt is a list of content blocks when the
  latest message or the history carries an attachment. Otherwise it is one
  string.
- The runner does not attach to the earlier Claude CLI session. That process
  died with the old Pod.

New runner, `codex-native` (`_auto_create_codex_terminal`):

- The launch config carries the persisted Codex thread id
  (`launch_config.external_session_id`).
- When the rollout is missing on this machine, a cold resume rebuilds it from
  server items (`_ensure_local_codex_resume_rollout` in
  `omnigent/codex_native.py`). This path needs `server_client` and raises
  `RuntimeError` without one.
- A fork resume clones the source rollout to a new thread id
  (`_clone_codex_rollout`, `_mint_codex_thread_id`) and patches the session's
  `external_session_id`.
- `preload_codex_thread_for_resume` loads the thread into the app-server.
  When Codex cannot read the rollout (`is_unreadable_thread_error`), the
  launch falls back to a fresh thread and posts a notice
  (`_post_codex_thread_reset_notice`). Any other failure closes the
  app-server and raises.
- `_codex_forward_known_thread` then forwards the existing thread.

The managed-sandbox side of a wake (`KubernetesSandboxLauncher.resume`, a new
launch token) is in `kubernetes-sandbox.md`, section 9.

## 7. Stream failures

### 7.1 Harness stream error with cause and pane, #6476

Code paths: `omnigent/runner/app.py` (`proxy_stream`, the
`except (httpx.HTTPError, RuntimeError)` arm; `_harness_stream_failure_message`;
`_live_terminal_pane_snapshot`), `omnigent/runner/resource_registry.py`
(`trim_terminal_output`). Commit `bcc1f558`. Tests:
`tests/runner/test_stream_failure_diagnostics.py`,
`tests/e2e/test_harness_stream_error_surfaces_cause.py`.

```mermaid
sequenceDiagram
    autonumber
    participant H as Harness subprocess
    participant P as proxy_stream
    participant M as _harness_stream_failure_message
    participant Q as Session queue
    participant SV as Server relay

    H--xP: socket error or RuntimeError mid-stream
    P->>P: log the exception
    P->>M: compose message from exc
    M->>M: _live_terminal_pane_snapshot and trim_terminal_output
    M-->>P: cause plus last captured terminal output
    P->>Q: response.failed source harness code connection_error
    P->>P: _on_proxy_stream_end marks the session desynced
    Q-->>SV: response.failed event
```

- Before #6476, this arm published the fixed text
  `Harness stream connection error.` and dropped `str(exc)` (commit message
  of `bcc1f558`).
- `_harness_stream_failure_message` now leads with the cause:
  `Harness stream connection error: <cause>`. It keeps the old text only
  when the cause is empty.
- `_live_terminal_pane_snapshot` walks the conversation's terminals
  (`terminal_registry.list_for_conversation`) and returns the first non-empty
  `last_pane_text()`, bounded by `trim_terminal_output`. When it finds one,
  the message gets a `Last captured terminal output:` block. A pane read that
  raises is logged and skipped.
- The error dict is
  `{"code": "connection_error", "message": ..., "type": type(exc).__name__}`.
  `proxy_stream` publishes it as `response.failed` with `source: harness`,
  then yields it to the caller.
- `_on_proxy_stream_end` adds the session to `_desynced_sessions` when the
  error code is `connection_error`.

### 7.2 codex-native launch preparation off the loop, #6497

Code paths: `omnigent/runner/native/orchestration.py`
(`_auto_create_codex_terminal`), `omnigent/runner/background_titles/codex_native.py`
(`generate_background_title`). Commit `3b15316c`. Tests:
`tests/runner/test_app_sessions_native_terminals_runtime.py`,
`tests/runner/test_background_session_title.py`.

- `build_codex_native_server` is synchronous. Its profile and model discovery
  can block on DNS or auth in SDK initialization (commit message and the code
  comment above the call).
- Both call sites now run it with `await asyncio.to_thread(...)`. The runner
  event loop stays free while the builder blocks.
- Why it matters, inference from sections 1, 2 and 4: one event loop runs the
  tunnel's pong replies, every session's `stream_session` heartbeat and
  `create_session`. A blocked loop delays all of them. The relay's 45 s read
  value does not act on this, because the tunnel transport applies no HTTPX
  timeout (section 4). The tunnel itself is what can fail. Any frame from
  the runner, including a pong, updates `last_frame_at`. `_ping_loop` closes
  the socket with 4003 on its first 30 s tick after more than 90 s without a
  frame. The runner's own `websockets` keepalive (`ping_timeout` 90 s) can
  also end the connection. A stall that long in one Codex launch could
  therefore drop the tunnel, and every session on the runner would enter the
  disconnect grace of section 5. The commit message claims only that
  heartbeats and other sessions keep progressing. The disconnect chain is
  this guide's reading, not a tested claim.
- The default executor runs this blocking call, and `_run_tunnel_from_env`
  bounds that pool to 8 workers by default.

### 7.3 Other failure surfaces

| Failure | What the user sees | Code path |
| --- | --- | --- |
| Harness returns non-200 on `POST /events` | `response.failed`, `source: harness`, with the status code | `proxy_stream` |
| Agent spec cannot be resolved for the turn | `response.failed` with "Failed to resolve the agent spec for this turn." | `proxy_stream`, `_eager_spec_error` |
| Context window overflow | `response.failed`, `source: llm`, code `context_length_exceeded` | `proxy_stream`, `_ContextWindowOverflow` arm |
| Harness subprocess fails to spawn | HTTP 503 `harness_spawn_failed` from session init | `_initialize_session` |
| Native terminal launch raises | Terminal start error event, session init still returns | `_launch_native_terminal`, `_publish_native_terminal_start_error` |
| Runner stream silent while the tunnel stays up | Nothing. The configured 45 s read timeout is not applied by the tunnel transport, so the relay keeps waiting | `_relay_runner_stream_once`, `_relay_timeout`; `WSTunnelTransport` |
| Tunnel closes, or `_ping_loop` sees no frame for more than 90 s and closes it with 4003 | Open relay requests fail with `ConnectionError`. The relay raises `_RelayTransportLost` and retries inside the grace | `_ping_loop`, `TunnelRegistry.deregister`, `_abort_request_state`, `_relay_runner_stream` |
| Runner gone past the grace while mid-turn | `failed` status and durable `runner_disconnected` labels | `_relay_runner_stream`, `_persist_session_status_error_labels` |
| Runner gone past the grace while idle | No failure. Liveness drives the reconnect prompt | `_relay_runner_stream`, `_runner_drop_interrupted_turn` |
| Runner process exits before its tunnel connects | `failed` with `runner_failed_to_start` and the host's exit report | `omnigent/host/connect.py` `_watch_runner`, server `_on_runner_exited` |

## 8. Teardown

Code paths: runner `omnigent/runner/_entry.py` (`_run_tunnel_from_env`
`finally`, `_stop_pm`, `_lifespan`), `omnigent/runner/transports/ws_tunnel/serve.py`
(`_graceful_drain`), `omnigent/runner/app.py` (`delete_session`,
`_drain_session_streams`), `omnigent/runtime/harnesses/process_manager.py`
(`release`, `shutdown`, `_close_entry`), `omnigent/runner/native/orchestration.py`
(`teardown_codex_native_app_server`, `teardown_all_codex_native_app_servers`);
host `omnigent/host/connect.py` (`_handle_stop`, `_stop_runner_proc`); server
`omnigent/server/routes/_sessions/helpers.py` (`_stop_session_host_runner`).

```mermaid
sequenceDiagram
    autonumber
    participant SV as Server
    participant HO as Host _handle_stop
    participant RN as Runner _run_tunnel_from_env
    participant TN as serve_tunnel
    participant PM as HarnessProcessManager
    participant CX as Codex app-servers

    alt user Stop
        SV->>HO: HostStopRunnerFrame
        HO->>RN: SIGTERM then SIGKILL after 5 s
    else idle timeout
        RN->>TN: tunnel_shutdown_event set
        TN->>TN: _graceful_drain sends DONE on each stream
        TN-->>SV: normal close handshake
    end
    RN->>RN: cancel tasks, stop direct attach
    RN->>RN: lifespan exit calls _stop_pm
    RN->>CX: teardown_all_codex_native_app_servers
    RN->>PM: shutdown releases every harness
    PM->>PM: _close_entry terminate_tree then kill_tree
```

Exit triggers, all in `_run_tunnel_from_env`:

- A signal sets `stop_event` (`_install_signal_handlers`).
- The parent-death thread sets `stop_event` when the host dies.
- The idle monitor sets `tunnel_shutdown_event` after `idle_timeout_s`
  without work. `_has_active_work` counts active turns, async tasks, timers,
  pending approvals and active harness turns as work.
- `serve_tunnel` returns or raises on its own (a fatal close code or an auth
  failure on a runner that never connected).

Graceful idle path:

- `_serve_tunnel_once` stops reading and calls `_graceful_drain`. That calls
  `_drain_session_streams`, which puts `None` on every session queue, so each
  `stream_session` sends `[DONE]`. It waits up to 5 s for dispatch tasks
  (`_GRACEFUL_SHUTDOWN_DRAIN_TIMEOUT_S`).
- The socket closes with a 5 s close timeout
  (`_GRACEFUL_SHUTDOWN_CLOSE_TIMEOUT_S`). The completed handshake shows that
  the server read the `[DONE]` frames.
- The outer wait gives the tunnel 15 s (`_GRACEFUL_SHUTDOWN_TUNNEL_TIMEOUT_S`)
  before the `finally` cancels it.
- On the server, `[DONE]` ends the relay without `_RelayTransportLost`, so no
  session is failed.

Stop from the web UI:

- `_stop_session_host_runner` sends `HostStopRunnerFrame` to the host and
  returns `True` only when the host acknowledges.
- `HostProcess._handle_stop` pops the runner from `_runners` first, so
  `_watch_runner` reads the exit as intended, then calls `_stop_runner_proc`:
  SIGTERM, wait 5 s, SIGKILL.
- The relay sees the transport drop with the intentional-stop marker set.
  `_relay_runner_stream` publishes `idle` and clears the error labels instead
  of `runner_disconnected`.

Runner shutdown, after the main wait ends:

- The `finally` logs `runner exiting: <reason>`, cancels the wait tasks,
  stops the direct-attach listener and exits the lifespan.
- `_stop_pm` cancels the sub-agent launch reaper and stops the pane reaper.
  Then it calls `teardown_all_codex_native_app_servers`. Each Codex
  app-server runs in its own process group, so without this it would outlive
  the runner (function docstring).
- `pm.shutdown()` stops the harness idle reaper and calls `release` for every
  conversation. `_close_entry` closes the client, runs `terminate_tree`, waits
  `_RELEASE_GRACE_S` (5 s), then runs `kill_tree`, and removes the socket.
- `_stop_pm` then shuts down the terminal registry and the MCP manager,
  closes the server client and removes the spec cache directory.

Per-session teardown (`DELETE /v1/sessions/{id}` on the runner,
`delete_session`):

- It cancels the active turn, clears the per-session maps and native ensure
  locks, and cancels the auto forwarder (`_cancel_auto_forwarder_task`).
  The `teardown_codex_native_app_server` docstring says the forwarder's
  `finally` closes the Codex app-server.
- It sends `forward_cancel` to the harness, runs
  `resource_registry.cleanup_session`, calls `process_manager.release`,
  deletes native bridge dirs and shuts down the session router.
- A harness subprocess idle for 1 hour (`_DEFAULT_IDLE_TIMEOUT_S`,
  `OMNIGENT_HARNESS_IDLE_TIMEOUT_S` overrides) is released by
  `_idle_reaper_loop` through `release(..., only_if_idle_cutoff=...)`, which
  skips an entry that became active during the pass.

When the runner process ends, the Pod continues to run `omnigent host`. Pod
deletion is the sandbox launcher's job (`KubernetesSandboxLauncher.terminate`,
see `kubernetes-sandbox.md`).

## Known gaps

- **The hello frame's `harnesses` list is static** and omits `codex-native`
  (`_send_hello`). `RunnerRouter._routed_pinned_runner` enforces the list,
  but only `client_for_conversation` reaches it, and no code under
  `omnigent/` calls that method at `88406340`. The production paths use
  `client_for_session_resources`, which does not read the list. A future
  caller of `client_for_conversation` would reject `codex-native` sessions
  with `RUNNER_CAPABILITY_MISMATCH`.
- **Configured HTTPX timeouts do not apply through the tunnel.** The 10 s
  session-init timeout and the relay's 45 s read timeout are passed to a
  client whose `WSTunnelTransport` ignores them (sections 2 and 4). Only
  `asyncio` deadlines (`wait_for` on `on_runner_connect` and on relay
  readiness) and the tunnel ping loop bound those waits.
- **#6497 covers two call sites only.** Other native launch configs
  (`_codex_native_launch_config` and the launch catalog calls in
  `_auto_create_codex_terminal`) were not checked here for blocking work on
  the loop. Issue #6496, which #6497 is "part of", was not read.
- **The disconnect chain in section 7.2 is inference.** No test reproduces a
  tunnel drop from a blocked Codex launch.
- **`claude-sdk` resume replays history in the first prompt.** A new runner
  cannot attach to the old Claude CLI session. Its first turn sends the
  history since the last compaction, with attachments as structured blocks
  (`_convert_raw_items_to_input`, `_build_prompt`). A session with no
  compaction sends its whole history.
- **The catch-up scan skips native harnesses** (`_catch_up_scan`). A
  `codex-native` message posted while the tunnel was down is not replayed by
  this scan. This guide did not trace whether another path delivers it.
- **Out of scope:** the host tunnel protocol, the browser terminal attach
  channels (`WSOpenFrame`, `omnigent/runner/direct_attach.py`), and policy
  evaluation inside `proxy_stream`.
- No ADRs exist in this repository (`docs/adr/` is absent at `88406340`), so
  this guide cites code, docstrings and commit messages only.
