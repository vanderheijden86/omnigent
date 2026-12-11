#!/usr/bin/env python3
"""Prove provider-created Jobs retain a granted PVC across replacement.

This local-cluster test starts real host processes without a server or model.
It does not prove session API authorization or platform admission enforcement.
"""

from __future__ import annotations

import argparse
import json
import secrets
import signal
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

import click
from kubernetes import client, config

from omnigent.onboarding.sandboxes.kubernetes import KubernetesSandboxLauncher


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kubeconfig", type=Path, required=True)
    parser.add_argument(
        "--image", required=True, help="Pinned host image already imported into k3d"
    )
    args = parser.parse_args()
    kubeconfig = str(args.kubeconfig.resolve())
    base = ["kubectl", "--kubeconfig", kubeconfig, "--request-timeout=10s"]

    def kubectl(*argv: str, body: dict[str, Any] | None = None) -> str:
        return subprocess.run(
            [*base, *argv],
            input=json.dumps(body) if body is not None else None,
            text=True,
            capture_output=True,
            timeout=70,
            check=True,
        ).stdout

    context = kubectl("config", "current-context").strip()
    if context != "k3d-local-mac-k3s":
        raise SystemExit(f"refusing non-test context: {context}")
    namespace = f"review-volume-proof-{uuid.uuid4().hex[:12]}"
    group = namespace + ".test.omnigent.ai"
    registry_resource = "sessionvolumegrants"
    crd_name = registry_resource + "." + group
    session_id = uuid.uuid4().hex
    passed = 0
    namespace_uid: str | None = None
    crd_uid: str | None = None

    def expired(_signal: int, _frame: object) -> None:
        raise TimeoutError("session volume proof exceeded 360 seconds")

    signal.signal(signal.SIGALRM, expired)
    signal.alarm(360)

    def check(name: str, condition: bool) -> None:
        nonlocal passed
        if not condition:
            raise AssertionError(name)
        passed += 1
        print(f"PASS {name}", flush=True)

    def resource(kind: str, name: str) -> dict[str, Any]:
        return json.loads(kubectl("get", kind, name, "-n", namespace, "-o", "json"))

    def apply(kind: str, name: str, **fields: Any) -> None:
        kubectl(
            "apply",
            "-f",
            "-",
            body={
                "apiVersion": f"{group}/v1alpha1" if kind == "SessionVolumeGrants" else "v1",
                "kind": kind,
                "metadata": {"name": name, "namespace": namespace},
                **fields,
            },
        )

    def wait_gone(job: str) -> None:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            pods = json.loads(
                kubectl("get", "pods", "-n", namespace, "-l", f"job-name={job}", "-o", "json")
            )
            if not pods["items"]:
                return
            time.sleep(0.5)
        raise AssertionError(f"owned Pods still exist for {job}")

    def pod_for(job: str) -> dict[str, Any]:
        pods = json.loads(
            kubectl("get", "pods", "-n", namespace, "-l", f"job-name={job}", "-o", "json")
        )["items"]
        assert len(pods) == 1
        return pods[0]

    def launcher(timeout_s: int = 5) -> KubernetesSandboxLauncher:
        return KubernetesSandboxLauncher(
            image=args.image,
            namespace=namespace,
            service_account="runner",
            env=(),
            kubeconfig=kubeconfig,
            in_cluster=False,
            node_selector={"kubernetes.io/arch": "arm64"},
            resources={
                "requests": {"cpu": "100m", "memory": "128Mi"},
                "limits": {"cpu": "1", "memory": "1Gi"},
            },
            pod_ready_timeout_s=100,
            session_pvc_binding={
                "registry_name": "grants",
                "registry_group": group,
                "registry_version": "v1alpha1",
                "registry_resource": registry_resource,
                "agents": ["review-proof-agent"],
                "mount_path": "/review-store",
                "timeout_s": timeout_s,
            },
        )

    def start(provider: KubernetesSandboxLauncher) -> str:
        job = provider.provision("volume-proof")
        provider.start_host(
            job,
            token=secrets.token_urlsafe(32),
            host_id="volume-proof-host",
            host_name="volume-proof",
            server_url="http://127.0.0.1:9",
            agent_name="review-proof-agent",
            session_id=session_id,
        )
        return job

    try:
        created = json.loads(
            kubectl(
                "create",
                "-f",
                "-",
                "-o",
                "json",
                body={
                    "apiVersion": "v1",
                    "kind": "Namespace",
                    "metadata": {"name": namespace},
                },
            )
        )
        namespace_uid = created["metadata"]["uid"]
        print(f"Test namespace: {namespace}", flush=True)
        definition = json.loads(
            kubectl(
                "create",
                "-f",
                "-",
                "-o",
                "json",
                body={
                    "apiVersion": "apiextensions.k8s.io/v1",
                    "kind": "CustomResourceDefinition",
                    "metadata": {"name": crd_name},
                    "spec": {
                        "group": group,
                        "scope": "Namespaced",
                        "names": {
                            "plural": registry_resource,
                            "singular": "sessionvolumegrant",
                            "kind": "SessionVolumeGrants",
                        },
                        "versions": [
                            {
                                "name": "v1alpha1",
                                "served": True,
                                "storage": True,
                                "schema": {
                                    "openAPIV3Schema": {
                                        "type": "object",
                                        "properties": {
                                            "data": {
                                                "type": "object",
                                                "additionalProperties": {"type": "string"},
                                            }
                                        },
                                    }
                                },
                            }
                        ],
                    },
                },
            )
        )
        crd_uid = definition["metadata"]["uid"]
        kubectl("wait", "--for=condition=Established", f"crd/{crd_name}", "--timeout=20s")
        apply("ServiceAccount", "runner", automountServiceAccountToken=False)
        apply(
            "ResourceQuota",
            "bounded-storage",
            spec={"hard": {"requests.storage": "128Mi", "persistentvolumeclaims": "2"}},
        )
        apply(
            "PersistentVolumeClaim",
            "review-one",
            spec={
                "accessModes": ["ReadWriteOnce"],
                "storageClassName": "local-path",
                "resources": {"requests": {"storage": "64Mi"}},
            },
        )
        claim_uid = resource("pvc", "review-one")["metadata"]["uid"]
        grant = {
            f"{session_id}.agent": "review-proof-agent",
            f"{session_id}.claim": "review-one",
            f"{session_id}.uid": claim_uid,
        }
        apply("SessionVolumeGrants", "grants", data=grant)

        first = launcher()
        job_one = start(first)
        pod_one = pod_for(job_one)
        volumes = pod_one["spec"]["volumes"]
        check(
            "only the granted claim is attached",
            [
                v["persistentVolumeClaim"]["claimName"]
                for v in volumes
                if "persistentVolumeClaim" in v
            ]
            == ["review-one"],
        )
        check(
            "Pod retains trusted session and PVC identities",
            pod_one["metadata"]["labels"]["omnigent.ai/session"] == session_id
            and pod_one["metadata"]["annotations"]["omnigent.ai/session-volume-uid"] == claim_uid,
        )
        print(
            f"Runner image ID: {pod_one['status']['containerStatuses'][0]['imageID']}", flush=True
        )
        kubectl(
            "exec",
            "-n",
            namespace,
            pod_one["metadata"]["name"],
            "-c",
            "host",
            "--",
            "python3",
            "-c",
            "from pathlib import Path; "
            "Path('/review-store/probe').write_text('before-replacement')",
        )
        first.terminate(job_one)
        wait_gone(job_one)
        check(
            "claim survives the first Job",
            resource("pvc", "review-one")["metadata"]["uid"] == claim_uid,
        )

        second = launcher()
        job_two = start(second)
        pod_two = pod_for(job_two)
        retained = kubectl(
            "exec",
            "-n",
            namespace,
            pod_two["metadata"]["name"],
            "-c",
            "host",
            "--",
            "cat",
            "/review-store/probe",
        )
        check(
            "fresh provider Job reads retained data",
            pod_one["metadata"]["uid"] != pod_two["metadata"]["uid"]
            and retained == "before-replacement",
        )
        second.terminate(job_two)
        wait_gone(job_two)

        for name, data, message in [
            ("missing grant expires without resources", {}, "timed out"),
            (
                "sibling agent is refused",
                {**grant, f"{session_id}.agent": "other-agent"},
                "mismatched",
            ),
            (
                "replaced claim UID is refused",
                {**grant, f"{session_id}.uid": "wrong-uid"},
                "replaced",
            ),
        ]:
            apply("SessionVolumeGrants", "grants", data=data)
            try:
                start(launcher(timeout_s=2))
            except click.ClickException as exc:
                assert message in str(exc), str(exc)
            else:
                raise AssertionError(f"denial did not fire: {name}")
            resources = json.loads(kubectl("get", "jobs,secrets", "-n", namespace, "-o", "json"))[
                "items"
            ]
            check(name, not resources)
        check(
            "retained claim has no Job owner",
            not resource("pvc", "review-one")["metadata"].get("ownerReferences"),
        )
    except Exception:
        print(f"=== session-volumes DONE pass={passed} fail=1 skip=0 ===", flush=True)
        raise
    finally:
        signal.alarm(90)
        if namespace_uid is not None:
            cfg = client.Configuration()
            config.load_kube_config(config_file=kubeconfig, client_configuration=cfg)
            cfg.retries = 0
            with client.ApiClient(cfg) as api:
                client.CoreV1Api(api).delete_namespace(
                    namespace,
                    body=client.V1DeleteOptions(
                        preconditions=client.V1Preconditions(uid=namespace_uid)
                    ),
                    _request_timeout=10,
                )
            kubectl("wait", "--for=delete", f"namespace/{namespace}", "--timeout=60s")
        if crd_uid is not None:
            kubectl(
                "delete",
                "--raw",
                f"/apis/apiextensions.k8s.io/v1/customresourcedefinitions/{crd_name}",
                "-f",
                "-",
                body={
                    "apiVersion": "v1",
                    "kind": "DeleteOptions",
                    "preconditions": {"uid": crd_uid},
                },
            )
            kubectl("wait", "--for=delete", f"crd/{crd_name}", "--timeout=20s")
    print(f"=== session-volumes DONE pass={passed} fail=0 skip=0 ===", flush=True)


if __name__ == "__main__":
    main()
