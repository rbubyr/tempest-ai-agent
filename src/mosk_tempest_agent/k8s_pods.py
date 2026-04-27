"""Wait for Tempest run-tests pods."""

from __future__ import annotations

import time
from datetime import datetime, timezone

from kubernetes.client import CoreV1Api

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _pod_creation_time(pod) -> datetime:
    t = pod.metadata.creation_timestamp
    if t is None:
        return _EPOCH
    return t

DEFAULT_TEMPEST_POD_PREFIX = "openstack-tempest-run-tests"


def _pod_ready(pod) -> bool:
    for cond in pod.status.conditions or []:
        if cond.type == "Ready" and cond.status == "True":
            return True
    return False


def read_pod_phase(v1: CoreV1Api, namespace: str, pod_name: str) -> str | None:
    """Return ``status.phase`` or None if the pod cannot be read."""
    try:
        p = v1.read_namespaced_pod(name=pod_name, namespace=namespace)
        return p.status.phase or ""
    except Exception:
        return None


def find_tempest_run_pod(
    v1: CoreV1Api,
    namespace: str,
    name_prefix: str = DEFAULT_TEMPEST_POD_PREFIX,
) -> tuple[str, str] | None:
    """
    Pick a tempest run-tests pod: Running+Ready first, else newest Succeeded/Failed.

    Returns (pod_name, phase) or None.
    """
    pods = v1.list_namespaced_pod(namespace=namespace).items or []
    candidates = [p for p in pods if (p.metadata.name or "").startswith(name_prefix)]
    if not candidates:
        return None
    for p in candidates:
        if p.status.phase == "Running" and _pod_ready(p):
            return (p.metadata.name or "", "Running")
    terminal = [p for p in candidates if p.status.phase in ("Succeeded", "Failed")]
    terminal.sort(key=_pod_creation_time, reverse=True)
    if terminal:
        ph = terminal[0].status.phase or ""
        return (terminal[0].metadata.name or "", ph)
    # Pending / Unknown — return newest anyway for diagnostics
    candidates.sort(key=_pod_creation_time, reverse=True)
    p0 = candidates[0]
    return (p0.metadata.name or "", p0.status.phase or "Unknown")


def wait_until_no_pod_name_prefix(
    v1: CoreV1Api,
    namespace: str,
    name_prefix: str = DEFAULT_TEMPEST_POD_PREFIX,
    timeout_seconds: int = 1800,
    poll_interval: float = 10.0,
) -> bool:
    """
    Poll until no pod name starts with ``name_prefix`` in the namespace.

    Used after disabling Tempest so the old run-tests Job/Pods can be torn down.
    """
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        pods = v1.list_namespaced_pod(namespace=namespace).items or []
        if not any((p.metadata.name or "").startswith(name_prefix) for p in pods):
            return True
        time.sleep(poll_interval)
    return False


def wait_tempest_run_pod_ready(
    v1: CoreV1Api,
    namespace: str,
    name_prefix: str = DEFAULT_TEMPEST_POD_PREFIX,
    timeout_seconds: int = 600,
    poll_interval: float = 5.0,
) -> str:
    """
    Poll until a pod name starting with name_prefix is Running and Ready.

    Returns the pod name.
    """
    deadline = time.monotonic() + timeout_seconds
    last_seen: list[str] = []
    while time.monotonic() < deadline:
        pods = v1.list_namespaced_pod(namespace=namespace)
        last_seen = []
        for pod in pods.items or []:
            name = pod.metadata.name or ""
            if not name.startswith(name_prefix):
                continue
            last_seen.append(f"{name}:{pod.status.phase}")
            if pod.status.phase != "Running":
                continue
            if _pod_ready(pod):
                return name
        time.sleep(poll_interval)
    detail = ", ".join(last_seen[:5]) if last_seen else "no matching pods"
    raise TimeoutError(
        f"No Ready Running pod with prefix {name_prefix!r} in namespace {namespace!r} "
        f"within {timeout_seconds}s (last: {detail})"
    )
