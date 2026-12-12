"""Session-owned hosts accept only their stored conversation family."""

import uuid
from pathlib import Path

import pytest

from omnigent.errors import ErrorCode, OmnigentError
from omnigent.stores.conversation_store.sqlalchemy_store import SqlAlchemyConversationStore
from omnigent.stores.host_store import HostStore, now_epoch


@pytest.fixture(params=[False, True], ids=["shared-db", "split-db"])
def scoped_store(tmp_path: Path, request: pytest.FixtureRequest):
    uri = f"sqlite:///{tmp_path / 'metadata.db'}"
    ap_uri = f"sqlite:///{tmp_path / 'conversations.db'}" if request.param else None
    store = SqlAlchemyConversationStore(uri, ap_uri)
    root = store.create_conversation()
    host_id = uuid.uuid4().hex
    HostStore(uri).register_managed_host(
        host_id=host_id,
        name="review",
        user_id="owner",
        token="test-token",
        provider="kubernetes",
        sandbox_id="job",
        token_expires_at=now_epoch() + 60,
        scope_session_id=root.id,
        scope_agent_name="review-agent",
    )
    return store, root, host_id


@pytest.mark.parametrize("factory", ["conversation", "bundled"])
def test_scoped_host_create_rejects_other_roots_without_orphan(scoped_store, factory):
    store, root, host_id = scoped_store
    other = store.create_conversation()
    for parent_id in (None, other.id):
        new_id = uuid.uuid4().hex
        with pytest.raises(OmnigentError) as error:
            if factory == "conversation":
                store.create_conversation(
                    conversation_id=new_id,
                    parent_conversation_id=parent_id,
                    host_id=host_id,
                    workspace="/review-store",
                )
            else:
                store._create_session_with_agent_with_id(
                    new_id,
                    agent_id=uuid.uuid4().hex,
                    agent_name="uploaded-agent",
                    agent_bundle_location="test/bundle",
                    agent_description=None,
                    parent_conversation_id=parent_id,
                    host_id=host_id,
                    workspace="/review-store",
                )
        assert error.value.code == ErrorCode.FORBIDDEN
        assert store.get_conversation(new_id) is None
    assert store.get_conversation(root.id).host_id is None


def test_scoped_host_accepts_root_and_descendants_and_rejects_fork(scoped_store):
    store, root, host_id = scoped_store
    store.set_host_id(root.id, host_id, workspace="/review-store")
    child = store.create_conversation(
        parent_conversation_id=root.id, host_id=host_id, workspace="/review-store"
    )
    grandchild = store.create_session_with_agent(
        agent_id=uuid.uuid4().hex,
        agent_name="child-agent",
        agent_bundle_location="test/bundle",
        agent_description=None,
        parent_conversation_id=child.id,
        host_id=host_id,
        workspace="/review-store",
    ).conversation
    assert grandchild.root_conversation_id == root.id
    assert grandchild.host_id == host_id
    fork = store.fork_conversation(root.id)
    with pytest.raises(OmnigentError) as error:
        store.set_host_id(fork.id, host_id, workspace="/review-store")
    assert error.value.code == ErrorCode.FORBIDDEN
    assert store.get_conversation(fork.id).host_id is None


def test_labels_cannot_authorize_cross_family_host_rebinding(scoped_store):
    store, root, host_id = scoped_store
    other = store.create_conversation()
    store.set_labels(other.id, {"root_conversation_id": root.id, "omnigent.ai/session": root.id})
    with pytest.raises(OmnigentError) as error:
        store.set_host_id(other.id, host_id, workspace="/review-store")
    assert error.value.code == ErrorCode.FORBIDDEN
    assert store.get_conversation(other.id).host_id is None
