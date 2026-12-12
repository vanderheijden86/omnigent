"""Authenticated HTTP attachment checks run before host-side work."""

import asyncio
import json
import uuid
from contextlib import suppress
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio

from omnigent.host.frames import (
    HostHelloFrame,
    HostLaunchRunnerFrame,
    HostStatFrame,
    decode_host_frame,
)
from omnigent.runner.identity import token_bound_runner_id
from omnigent.runtime.agent_cache import AgentCache
from omnigent.server.app import create_app
from omnigent.server.auth import LEVEL_OWNER, UnifiedAuthProvider
from omnigent.stores.agent_store.sqlalchemy_store import SqlAlchemyAgentStore
from omnigent.stores.artifact_store.local import LocalArtifactStore
from omnigent.stores.comment_store.sqlalchemy_store import SqlAlchemyCommentStore
from omnigent.stores.conversation_store.sqlalchemy_store import SqlAlchemyConversationStore
from omnigent.stores.file_store.sqlalchemy_store import SqlAlchemyFileStore
from omnigent.stores.host_store import HostStore, now_epoch
from omnigent.stores.permission_store.sqlalchemy_store import SqlAlchemyPermissionStore
from tests.server.helpers import build_agent_bundle, create_test_agent

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def review_host(runtime_init, db_uri, tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIGENT_LOCAL_SINGLE_USER", "0")
    owner = "review-owner@example.invalid"
    store = SqlAlchemyConversationStore(db_uri)
    hosts = HostStore(db_uri)
    permissions = SqlAlchemyPermissionStore(db_uri)
    artifacts = LocalArtifactStore(str(tmp_path / "artifacts"))
    app = create_app(
        agent_store=SqlAlchemyAgentStore(db_uri),
        conversation_store=store,
        file_store=SqlAlchemyFileStore(db_uri),
        comment_store=SqlAlchemyCommentStore(db_uri),
        artifact_store=artifacts,
        agent_cache=AgentCache(artifact_store=artifacts, cache_dir=tmp_path / "cache"),
        host_store=hosts,
        permission_store=permissions,
        auth_provider=UnifiedAuthProvider(source="header", local_single_user=False),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        headers={"X-Forwarded-Email": owner},
        timeout=5,
    ) as client:
        agent = await create_test_agent(client, user=owner)
        root = store.create_conversation(agent_id=agent["id"])
        other = store.create_conversation(agent_id=agent["id"])
        for conv in (root, other):
            permissions.grant(owner, conv.id, LEVEL_OWNER)
        host_id = uuid.uuid4().hex
        hosts.register_managed_host(
            host_id=host_id,
            name="review",
            user_id=owner,
            token="test-token",
            provider="kubernetes",
            sandbox_id="job",
            token_expires_at=now_epoch() + 60,
            scope_session_id=root.id,
            scope_agent_name="review-agent",
        )
        hosts.upsert_on_connect(host_id, "review", owner)
        conn = app.state.host_registry.register(
            host_id=host_id,
            ws=SimpleNamespace(),
            owner=owner,
            hello=HostHelloFrame(version="test", frame_protocol_version=1, name="review"),
        )
        frames = []

        async def answer_frames():
            deadline = asyncio.get_running_loop().time() + 20
            while True:
                remaining = deadline - asyncio.get_running_loop().time()
                raw = await asyncio.wait_for(
                    conn.outbound_queue.get(), timeout=max(remaining, 0.01)
                )
                if raw is None:
                    return
                frame = decode_host_frame(raw)
                frames.append(frame)
                if isinstance(frame, HostStatFrame):
                    conn.pending_stats.pop(frame.request_id).set_result(
                        {
                            "status": "ok",
                            "exists": True,
                            "type": "directory",
                            "canonical_path": frame.path,
                            "error": None,
                        }
                    )
                elif isinstance(frame, HostLaunchRunnerFrame):
                    conn.pending_launches.pop(frame.request_id).set_result(
                        {
                            "status": "launched",
                            "runner_id": token_bound_runner_id(frame.binding_token),
                            "error": None,
                        }
                    )

        drain = asyncio.create_task(answer_frames())
        try:
            yield SimpleNamespace(
                client=client,
                store=store,
                root=root,
                other=other,
                host_id=host_id,
                frames=frames,
                agent_id=agent["id"],
            )
        finally:
            conn.outbound_queue.put_nowait(None)
            try:
                await asyncio.wait_for(drain, timeout=1)
            finally:
                if not drain.done():
                    drain.cancel()
                    with suppress(asyncio.CancelledError):
                        await drain


@pytest.mark.parametrize("form", ["json", "bundle"])
@pytest.mark.parametrize("parent", ["none", "unrelated"])
async def test_unrelated_create_denied_before_host_frames(review_host, form, parent):
    h = review_host
    body = {"host_id": h.host_id, "workspace": "/review-store"}
    if parent == "unrelated":
        body["parent_session_id"] = h.other.id
    if form == "json":
        response = await h.client.post("/v1/sessions", json={**body, "agent_id": h.agent_id})
    else:
        response = await h.client.post(
            "/v1/sessions",
            data={"metadata": json.dumps(body)},
            files={
                "bundle": (
                    "agent.tar.gz",
                    build_agent_bundle(name="uploaded-child"),
                    "application/gzip",
                )
            },
        )
    assert response.status_code == 403, response.text
    assert response.json()["error"]["message"] == "host belongs to another session family"
    assert h.frames == []


async def test_explicit_launch_rejects_unrelated_owned_session_before_frames(review_host):
    h = review_host
    response = await h.client.post(
        f"/v1/hosts/{h.host_id}/runners",
        json={"session_id": h.other.id, "workspace": "/review-store"},
    )
    assert response.status_code == 403, response.text
    assert h.frames == []
    assert h.store.get_conversation(h.other.id).runner_id is None


@pytest.mark.parametrize("child", [False, True])
async def test_explicit_launch_accepts_owned_session_family(review_host, child):
    h = review_host
    target = h.root
    if child:
        target = h.store.create_conversation(parent_conversation_id=h.root.id, agent_id=h.agent_id)
    response = await h.client.post(
        f"/v1/hosts/{h.host_id}/runners",
        json={"session_id": target.id, "workspace": "/review-store"},
    )
    assert response.status_code == 200, response.text
    assert h.store.get_conversation(target.id).host_id == h.host_id
    assert any(isinstance(frame, HostLaunchRunnerFrame) for frame in h.frames)


@pytest.mark.parametrize("form", ["json", "bundle"])
async def test_child_create_keeps_authorized_host_binding(review_host, form):
    h = review_host
    body = {"host_id": h.host_id, "workspace": "/review-store", "parent_session_id": h.root.id}
    if form == "json":
        response = await h.client.post("/v1/sessions", json={**body, "agent_id": h.agent_id})
    else:
        response = await h.client.post(
            "/v1/sessions",
            data={"metadata": json.dumps(body)},
            files={
                "bundle": (
                    "agent.tar.gz",
                    build_agent_bundle(name="uploaded-child"),
                    "application/gzip",
                )
            },
        )
    assert response.status_code == 201, response.text
    session_id = response.json()["id" if form == "json" else "session_id"]
    conv = h.store.get_conversation(session_id)
    assert conv.root_conversation_id == h.root.id
    assert conv.host_id == h.host_id
    assert any(isinstance(frame, HostLaunchRunnerFrame) for frame in h.frames)
