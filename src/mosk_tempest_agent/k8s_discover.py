"""Discover CRD API versions using the Kubernetes dynamic client."""

from __future__ import annotations

from typing import Any

from kubernetes import dynamic
from kubernetes.client import ApiClient

from src.mosk_tempest_agent.k8s_osdpl import OSDPL_GROUP, OSDPL_PLURAL


def discover_openstackdeployment_versions(api_client: ApiClient) -> list[dict[str, Any]]:
    """
    List discovered `openstackdeployments` resources under lcm.mirantis.com.

    Uses DynamicClient discovery (read-only). Prefer entries with ``preferred: true``.
    """
    dyn = dynamic.DynamicClient(api_client)
    out: list[dict[str, Any]] = []
    try:
        for r in dyn.resources.search(group=OSDPL_GROUP):
            if getattr(r, "name", None) != OSDPL_PLURAL:
                continue
            out.append(
                {
                    "api_version": r.api_version,
                    "group_version": r.group_version,
                    "kind": r.kind,
                    "preferred": bool(getattr(r, "preferred", False)),
                }
            )
    except Exception as exc:  # noqa: BLE001 — discovery varies by cluster RBAC
        return [{"error": str(exc)}]
    return sorted(out, key=lambda x: (not x.get("preferred", False), x.get("api_version", "")))
