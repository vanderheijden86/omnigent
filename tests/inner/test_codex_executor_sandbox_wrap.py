"""The codex-native app-server spawn must honour ``os_env.sandbox``.

Upstream issue #5693: ``codex_executor`` spawns ``codex app-server`` through
``create_subprocess_exec`` directly, with no bwrap/seatbelt wrap and no egress
proxy, so an agent's ``os_env.sandbox`` has no effect on the codex-native
harness at all. Only the ``sys_os_*`` helpers and terminals are wrapped today.

These tests pin the desired behaviour: when a spec declares an active sandbox,
the app-server is launched through the sandbox launcher, and Codex's own nested
sandbox is stood down so Omnigent's jail is the sole boundary. When the wrap is
infeasible the spawn degrades to today's unwrapped launch *and keeps Codex's own
sandbox*, because a degrade that also disabled Codex's protection would leave the
agent less confined than before the feature existed.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

from omnigent.inner import sandbox as sandbox_module
from omnigent.inner.codex_executor import (
    CodexExecutor,
    _CodexAppServerSession,
    _CodexSessionState,
    _effective_sandbox_mode,
    _sandbox_mode,
)
from omnigent.inner.datamodel import OSEnvSandboxSpec, OSEnvSpec
from omnigent.inner.sandbox import _default_sandbox_for_platform


class _FakePipe:
    async def read(self, n: int) -> bytes:
        return b""

    def write(self, data: bytes) -> None:
        return None

    async def drain(self) -> None:
        return None

    def close(self) -> None:
        return None


class _FakeProcess:
    def __init__(self) -> None:
        self.stdin = _FakePipe()
        self.stdout = _FakePipe()
        self.stderr = _FakePipe()
        self.returncode: int | None = None
        self.pid = 4242

    def terminate(self) -> None:
        self.returncode = 0

    def kill(self) -> None:
        self.returncode = -9

    async def wait(self) -> int:
        return self.returncode or 0


def _active_sandbox_spec(cwd: Path) -> OSEnvSpec:
    """A spec asking for the platform's real sandbox backend.

    Uses the concrete platform default rather than ``auto``: the loader
    normalises ``auto`` before a spec ever reaches the executor, so a concrete
    type is what production actually delivers here.
    """
    return OSEnvSpec(
        cwd=str(cwd),
        sandbox=OSEnvSandboxSpec(
            type=_default_sandbox_for_platform().type,
            write_paths=["."],
        ),
    )


async def _spawn_and_capture(
    session: _CodexAppServerSession,
    env_out: dict[str, str] | None = None,
) -> list[str]:
    captured: list[str] = []
    process = _FakeProcess()

    async def _fake_create_subprocess_exec(*args: Any, **kwargs: Any) -> _FakeProcess:
        captured.extend(str(a) for a in args)
        if env_out is not None:
            env_out.update(kwargs.get("env") or {})
        return process

    session._request = AsyncMock(return_value={"result": {}})  # type: ignore[method-assign]
    with patch(
        "omnigent.inner.codex_executor._create_subprocess_exec",
        new=_fake_create_subprocess_exec,
    ):
        await session.start()
        await session.close()
    return captured


async def test_app_server_spawn_is_wrapped_when_sandbox_is_active(tmp_path: Path) -> None:
    """An active os_env.sandbox puts the app-server behind the sandbox launcher."""
    session = _CodexAppServerSession(
        codex_path="/test/codex",
        cwd=str(tmp_path),
        env={},
        tool_executor=None,
        os_env_spec=_active_sandbox_spec(tmp_path),
    )

    argv = await _spawn_and_capture(session)

    # argv[0] is the generated launcher, not the codex binary; the launcher
    # re-execs itself under bwrap/seatbelt before exec'ing the real target.
    assert argv[0] != "/test/codex"
    assert "omnigent-sandbox-" in argv[0]
    # The subcommand still reaches codex through the launcher.
    assert argv[1] == "app-server"
    assert session.sandbox_wrapped is True


async def test_app_server_spawn_is_unwrapped_when_sandbox_is_none(tmp_path: Path) -> None:
    """``sandbox.type: none`` keeps today's direct spawn, byte for byte."""
    session = _CodexAppServerSession(
        codex_path="/test/codex",
        cwd=str(tmp_path),
        env={},
        tool_executor=None,
        os_env_spec=OSEnvSpec(cwd=str(tmp_path), sandbox=OSEnvSandboxSpec(type="none")),
    )

    argv = await _spawn_and_capture(session)

    assert argv[0] == "/test/codex"
    assert argv[1] == "app-server"
    assert session.sandbox_wrapped is False


async def test_spawn_degrades_to_unwrapped_when_the_wrap_is_infeasible(
    tmp_path: Path,
) -> None:
    """A wrap that cannot be built degrades instead of killing the session.

    Mirrors the #2749 contract for the claude-sdk CLI wrap: the agent keeps
    running rather than dying at spawn. ``sandbox_wrapped`` stays False so the
    caller knows Codex's own sandbox must remain in force.
    """
    session = _CodexAppServerSession(
        codex_path="/test/codex",
        cwd=str(tmp_path),
        env={},
        tool_executor=None,
        os_env_spec=_active_sandbox_spec(tmp_path),
    )

    with patch(
        "omnigent.inner.codex_executor.create_exec_launcher",
        side_effect=OSError("no launcher for you"),
    ):
        argv = await _spawn_and_capture(session)

    assert argv[0] == "/test/codex"
    assert argv[1] == "app-server"
    assert session.sandbox_wrapped is False


async def test_spawn_degrades_when_the_backend_is_unavailable_here(tmp_path: Path) -> None:
    """A spec naming a backend this platform has no implementation for degrades.

    An agent authored for Linux (``linux_bwrap``) that lands on a macOS host, or
    the reverse, must not be unspawnable. ``resolve_sandbox`` raises
    ``NotImplementedError`` for an unregistered backend; that is an infeasible
    wrap, not a fatal error.
    """
    other = (
        "darwin_seatbelt"
        if _default_sandbox_for_platform().type != "darwin_seatbelt"
        else "linux_bwrap"
    )
    session = _CodexAppServerSession(
        codex_path="/test/codex",
        cwd=str(tmp_path),
        env={},
        tool_executor=None,
        os_env_spec=OSEnvSpec(cwd=str(tmp_path), sandbox=OSEnvSandboxSpec(type=other)),
    )

    with patch(
        "omnigent.inner.codex_executor.resolve_sandbox",
        side_effect=NotImplementedError(f"sandbox type '{other}' is not implemented"),
    ):
        argv = await _spawn_and_capture(session)

    assert argv[0] == "/test/codex"
    assert session.sandbox_wrapped is False


async def test_no_os_env_spec_keeps_the_direct_spawn(tmp_path: Path) -> None:
    """No spec at all is the pre-existing default and must not change."""
    session = _CodexAppServerSession(
        codex_path="/test/codex",
        cwd=str(tmp_path),
        env={},
        tool_executor=None,
    )

    argv = await _spawn_and_capture(session)

    assert argv[0] == "/test/codex"
    assert session.sandbox_wrapped is False


async def test_wrap_grants_codex_its_own_home(tmp_path: Path) -> None:
    """The sandbox must let Codex write the CODEX_HOME it was just handed.

    ``start()`` points CODEX_HOME at a private directory and the app-server
    writes its config and conversation history there. If the jail does not
    grant it, the wrap succeeds and Codex then fails at runtime on a read-only
    filesystem — the wrap has to carry the grant its own launch depends on.
    """
    captured: dict[str, Any] = {}
    real = sandbox_module.create_exec_launcher

    session = _CodexAppServerSession(
        codex_path="/test/codex",
        cwd=str(tmp_path),
        env={},
        tool_executor=None,
        os_env_spec=_active_sandbox_spec(tmp_path),
    )

    def _spy(target_path: str, sandbox: Any) -> str:
        # Captured at wrap time: ``close()`` clears ``_codex_home_dir``, and
        # this is the moment the grant has to be right anyway.
        captured["write_roots"] = [str(p) for p in sandbox.write_roots]
        captured["codex_home"] = str(session._codex_home_dir)
        return real(target_path, sandbox)

    with patch("omnigent.inner.codex_executor.create_exec_launcher", new=_spy):
        await _spawn_and_capture(session)

    assert session.sandbox_wrapped is True
    # Granted explicitly, not merely by sitting under cwd: when the cwd is
    # read-only ``start()`` falls back to the system temp dir, which no cwd
    # grant covers, and that is exactly when Codex would fail at runtime.
    assert captured["codex_home"] in captured["write_roots"], (
        f"CODEX_HOME {captured['codex_home']} is not an explicit write root; "
        f"got {captured['write_roots']}"
    )


class _FakeEgressHandle:
    def __init__(self, tmpdir: Path) -> None:
        self.relay_port = 45678
        self.socket_path = tmpdir / "egress.sock"
        self.ca_bundle_path = tmpdir / "ca.pem"
        self.auth_token: str | None = None
        self.stopped = False

    def stop(self) -> None:
        self.stopped = True


async def test_egress_rules_are_enforced_for_the_codex_process(tmp_path: Path) -> None:
    """``egress_rules`` must filter Codex's own traffic, not just the helpers.

    Today they are a no-op for codex-native: a shell ``curl`` from inside Codex
    to a host nobody allow-listed simply succeeds, because the process tree
    carries no proxy env and no relay. The rules have to reach this spawn.
    """
    spec = OSEnvSpec(
        cwd=str(tmp_path),
        sandbox=OSEnvSandboxSpec(
            type=_default_sandbox_for_platform().type,
            write_paths=["."],
            egress_rules=["GET api.github.com/**"],
        ),
    )
    started: dict[str, Any] = {}
    handles: list[_FakeEgressHandle] = []

    def _fake_start(**kwargs: Any) -> _FakeEgressHandle:
        started.update(kwargs)
        handle = _FakeEgressHandle(kwargs["tmpdir"])
        handles.append(handle)
        return handle

    session = _CodexAppServerSession(
        codex_path="/test/codex",
        cwd=str(tmp_path),
        env={},
        tool_executor=None,
        os_env_spec=spec,
    )

    child_env: dict[str, str] = {}
    with patch("omnigent.inner.codex_executor.start_egress_proxy", new=_fake_start):
        await _spawn_and_capture(session, env_out=child_env)

    assert session.sandbox_wrapped is True
    assert started["rules"] == ["GET api.github.com/**"]
    # The child's TLS clients must route through the relay and trust its CA.
    assert child_env["HTTPS_PROXY"].endswith(":45678")
    assert child_env["SSL_CERT_FILE"] == str(handles[0].ca_bundle_path)
    # Torn down with the session, not leaked for the life of the process.
    assert handles[0].stopped is True


async def test_no_egress_proxy_when_no_rules_are_declared(tmp_path: Path) -> None:
    """An active sandbox without egress_rules starts no proxy at all."""
    started: list[Any] = []

    def _fake_start(**kwargs: Any) -> Any:
        started.append(kwargs)
        raise AssertionError("no proxy should be started without egress_rules")

    session = _CodexAppServerSession(
        codex_path="/test/codex",
        cwd=str(tmp_path),
        env={},
        tool_executor=None,
        os_env_spec=_active_sandbox_spec(tmp_path),
    )

    child_env: dict[str, str] = {}
    with patch("omnigent.inner.codex_executor.start_egress_proxy", new=_fake_start):
        await _spawn_and_capture(session, env_out=child_env)

    assert started == []
    assert "HTTPS_PROXY" not in child_env


def test_wrapped_session_stands_codex_own_sandbox_down(tmp_path: Path) -> None:
    """Behind Omnigent's jail, Codex's nested sandbox is redundant.

    Two sandboxes in series means the inner one silently narrows what the
    operator's ``os_env`` grants: a ``write_paths`` grant Omnigent honours would
    still be refused by Codex's own workspace-write rules. Omnigent's jail is
    the declared boundary, so it becomes the only one.
    """
    spec = _active_sandbox_spec(tmp_path)

    assert _effective_sandbox_mode(spec, sandbox_wrapped=True) == "danger-full-access"


def test_unwrapped_session_keeps_codex_own_sandbox(tmp_path: Path) -> None:
    """The safety property of the degrade: never disarm both sandboxes.

    If the wrap failed and we still told Codex to run full-access, the agent
    would end up *less* confined than before this feature existed. The mode may
    only be relaxed when Omnigent's jail actually took effect.
    """
    spec = _active_sandbox_spec(tmp_path)

    assert _effective_sandbox_mode(spec, sandbox_wrapped=False) == _sandbox_mode(spec)
    assert _effective_sandbox_mode(spec, sandbox_wrapped=False) != "danger-full-access"


def test_executor_threads_its_os_env_spec_into_the_session(tmp_path: Path) -> None:
    """The spec must actually reach the session, or the wrap never happens."""
    captured: dict[str, Any] = {}

    def _factory(**kwargs: Any) -> Any:
        captured.update(kwargs)
        return object()

    spec = _active_sandbox_spec(tmp_path)
    with patch("omnigent.inner.codex_executor._find_codex_cli", return_value="/usr/bin/codex"):
        executor = CodexExecutor(os_env=spec, app_session_factory=_factory)

    state = _CodexSessionState()
    asyncio.run(
        executor._ensure_app_session(
            state,
            signature=(None, "", "", ""),
            effective_cwd=str(tmp_path),
        )
    )

    assert captured["os_env_spec"] is spec
