# Session volume grants

The Kubernetes provider can resolve one writable claim from a platform-owned
custom resource for selected built-in agents. It waits before creating the host token
Secret or Runner workload. Ordinary agents retain their configured static mounts.

This provider feature is not an admission boundary. Enable it only with platform
RBAC and admission that deny forged identities, sibling claims and changed mount
paths. A deployment that permits arbitrary Pod or Job creation can bypass a
provider-side check. The platform remains responsible for quotas and retention.

## Deployment configuration

```yaml
sandbox:
  provider: kubernetes
  server_url: http://omnigent.omnigent.svc.cluster.local:8080
  kubernetes:
    namespace: omnigent-sandboxes
    session_pvc_binding:
      registry_name: review-volume-grants
      registry_group: review.omnigent.ai
      registry_version: v1alpha1
      registry_resource: sessionvolumegrants
      agents: [review-project-agent]
      mount_path: /review-store
      timeout_s: 60
```

Use dedicated built-in identities for workloads that require a grant. The list is
an exact match against the server-resolved agent name. User-created lookalikes
receive no classifier and no session volume. The mount path is deployment-owned,
must not overlap static PVC or Secret mounts, and cannot shadow image directories.
The timeout is an integer from 1 to 300 seconds, with a default of 60.

The platform installs the registry CRD. The provider reads its top-level `data`
map through the configured group, version, resource and name. These values come
from deployment configuration, never a session request.

## Grant record

The custom resource lives in the Runner namespace. For a stored session ID of
`0123456789abcdef0123456789abcdef`, its data contains these three entries:

```yaml
apiVersion: review.omnigent.ai/v1alpha1
kind: SessionVolumeGrants
metadata:
  name: review-volume-grants
  namespace: omnigent-sandboxes
data:
  0123456789abcdef0123456789abcdef.agent: review-project-agent
  0123456789abcdef0123456789abcdef.claim: review-run-one
  0123456789abcdef0123456789abcdef.uid: 11111111-2222-3333-4444-555555555555
```

The platform creates the claim first and reads its actual UID. It writes all three
entries atomically using the custom resource resourceVersion as a compare-and-swap
condition. The provider checks the exact agent, claim name and live PVC UID. It
rejects a partial record, a different agent, a replaced claim or a deleting claim.
It also stamps `omnigent.ai/session-volume-uid` on the Job and Pod template so
admission can compare the resolved UID against the current grant.

## Launch and recovery

Session creation returns its stored ID while provisioning runs in the background.
The trusted dispatcher can then request the platform grant. An absent record,
missing custom resource or missing claim waits only until the configured deadline.
Transient API failures retry within that same deadline. Authorization failures
fail immediately. No token Secret or Runner Job exists while the provider waits.

Replacement and wake resolve the grant again. A new session can receive the same
retained claim only through a new platform-authorized record. Never derive that
authorization from task text, caller labels or a claim name supplied by an agent.
Keep one writer for the run and observe the previous Pod gone before replacement.

Managed hosts persist the provisioning session and built-in agent as an immutable
pair when the provider requires a session volume. Child-triggered replacement and
wake use that pair. Removing the required-agent configuration refuses recovery
before changing provider resources or re-arming credentials. Existing ordinary
hosts remain unscoped. The paired columns require the managed-host scope migration.

Host-backed session creation and explicit host launch compare the stored session
root with that host identity before workspace probes, model queries or launch
frames. A new root, unrelated child or fork cannot attach to the host. A child of
the provisioning root can attach. Both conversation creation factories and the
host-binding store method enforce the same rule, including deployments that keep
conversation roots and host metadata in separate databases. Caller labels cannot
authorize attachment.

These checks do not confine runner-ID reuse or owner credentials. Those
authorization boundaries must also pass before a deployment enables review
volumes. The HTTP regression uses trusted-header authentication and a simulated
host transport. It does not prove scoped Runner credentials or a Kubernetes
managed-session deployment.

Run the attachment regressions from the Omnigent checkout:

```sh
uv run --no-sync pytest -q -o addopts= --timeout=30 \
  tests/stores/test_host_session_scope.py \
  tests/server/integration/test_host_session_scope.py
```

## Platform obligations

Use a custom resource for admission parameters. Kubernetes issue
[#133827](https://github.com/kubernetes/kubernetes/issues/133827) records stale
ConfigMap parameter caches after policy removal and recreation. Local Kubernetes
1.33.6 reproduced this failure. A stale authorization cache is unsuitable for
grant revocation. Test policy reinstallation and subsequent grant changes.


The server needs `get` on the named custom resource and on relevant claims. It does not
need permission to create or change those resources. Only the trusted platform
writer may change grants. Admission must enforce the same session, built-in agent,
claim, UID and fixed mount path for both Runner Jobs and their Pods. It must also
authenticate the creator and reject a stale grant between lookup and Job creation.

The provider neither creates nor deletes claims. Keep their lifetime independent
of Runner Jobs, enforce storage quotas, and separate application release from
evidence retirement. Revoking a grant prevents subsequent launches only when
admission also enforces it. It does not detach a volume from an already running Pod.
