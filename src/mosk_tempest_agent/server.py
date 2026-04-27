"""MCP server: OSDPL Tempest controls and log fetch."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Annotated

from mcp.server.fastmcp import FastMCP

from mosk_tempest_agent import k8s_osdpl
from mosk_tempest_agent.k8s_client import core_v1_api, custom_objects_api, load_api_client
from mosk_tempest_agent.k8s_discover import discover_openstackdeployment_versions
from mosk_tempest_agent.k8s_pods import (
    DEFAULT_TEMPEST_POD_PREFIX,
    find_tempest_run_pod,
    read_pod_phase,
    wait_tempest_run_pod_ready,
    wait_until_no_pod_name_prefix,
)

mcp = FastMCP("MOSK Tempest agent")


@mcp.tool()
def osdpl_discover_versions(
    kubeconfig: Annotated[str | None, "Path to kubeconfig file"] = None,
    context: Annotated[str | None, "kubectl context name"] = None,
) -> str:
    """List OpenStackDeployment API versions from the cluster (dynamic client discovery, read-only)."""
    api_client = load_api_client(kubeconfig, context)
    rows = discover_openstackdeployment_versions(api_client)
    return json.dumps({"openstackdeployments": rows}, indent=2)


@mcp.tool()
def osdpl_get(
    osdpl_name: Annotated[str, "OpenStackDeployment resource name"],
    namespace: Annotated[str, "Kubernetes namespace"] = "openstack",
    kubeconfig: Annotated[str | None, "Path to kubeconfig file; omit for default/KUBECONFIG"] = None,
    context: Annotated[str | None, "kubectl context name"] = None,
    api_version: Annotated[str, "OSDPL CRD version, e.g. v1alpha1"] = k8s_osdpl.OSDPL_VERSION_DEFAULT,
) -> str:
    """Fetch OpenStackDeployment and return spec summary (features.services, tempest script preview, image)."""
    co = custom_objects_api(kubeconfig, context)
    obj = k8s_osdpl.get_osdpl(co, namespace, osdpl_name, version=api_version)
    spec = obj.get("spec") or {}
    summary = {
        "name": obj.get("metadata", {}).get("name"),
        "namespace": namespace,
        "apiVersion": obj.get("apiVersion"),
        "summary": k8s_osdpl.osdpl_spec_summary(spec),
    }
    return json.dumps(summary, indent=2)


@mcp.tool()
def osdpl_plan_tempest(
    osdpl_name: Annotated[str, "OpenStackDeployment resource name"],
    mode: Annotated[str, "'sleep' or 'run' — same semantics as osdpl_apply_tempest"],
    namespace: Annotated[str, "Kubernetes namespace"] = "openstack",
    kubeconfig: Annotated[str | None, "Path to kubeconfig file"] = None,
    context: Annotated[str | None, "kubectl context name"] = None,
    api_version: Annotated[str, "OSDPL CRD version"] = k8s_osdpl.OSDPL_VERSION_DEFAULT,
    tempest_image: Annotated[
        str | None,
        "Override values.images.tags.tempest_run_tests; omit or empty to strip tag (chart default)",
    ] = None,
    tempest_args: Annotated[str | None, "For mode=run: arguments after tempest run --config-file"] = None,
) -> str:
    """Return JSON before/after summary for a Tempest OSDPL merge without applying (dry plan only)."""
    co = custom_objects_api(kubeconfig, context)
    obj = k8s_osdpl.get_osdpl(co, namespace, osdpl_name, version=api_version)
    spec = obj.get("spec") or {}
    plan = k8s_osdpl.plan_merge_json(spec, mode, tempest_args, tempest_image)
    return plan


@mcp.tool()
def osdpl_apply_tempest(
    osdpl_name: Annotated[str, "OpenStackDeployment resource name"],
    mode: Annotated[str, "'sleep' keeps tempest pod alive; 'run' executes tempest inside the chart script"],
    namespace: Annotated[str, "Kubernetes namespace"] = "openstack",
    kubeconfig: Annotated[str | None, "Path to kubeconfig file"] = None,
    context: Annotated[str | None, "kubectl context name"] = None,
    api_version: Annotated[str, "OSDPL CRD version"] = k8s_osdpl.OSDPL_VERSION_DEFAULT,
    tempest_image: Annotated[
        str | None,
        "Override values.images.tags.tempest_run_tests; omit or empty to remove that key so "
        "Rockoon uses the chart default image",
    ] = None,
    tempest_args: Annotated[
        str | None,
        "For mode=run: arguments appended after tempest run --config-file /etc/tempest/tempest.conf "
        "(e.g. '--smoke' or '--regex foo')",
    ] = None,
    dry_run: Annotated[bool, "If true, only return planned summary without applying"] = False,
    force_rerun: Annotated[
        bool,
        "Default true: when Tempest is already enabled, temporarily remove the tempest feature "
        "(Rockoon rerun recipe), wait for run-tests pods to disappear, then re-apply so Rockoon "
        "does not ignore an otherwise unchanged merge. Set false for a single merge+replace only "
        "(lighter, but changes may not roll the Job).",
    ] = True,
    force_rerun_wait_seconds: Annotated[
        int,
        "Max seconds to wait for old openstack-tempest-run-tests-* pods to vanish after strip.",
    ] = 1800,
) -> str:
    """
    Merge Tempest into OSDPL: adds tempest to spec.features.services and sets
    spec.services.tempest.tempest.values.conf.script (sleep or run). ``tempest_image`` set pins
    ``values.images.tags.tempest_run_tests``; omitted or empty removes that tag so the chart
    default image is used.

    When ``force_rerun`` is true (the default), performs the Mirantis/Rockoon **rerun Tempest**
    sequence from docs (disable feature → wait for cleanup → enable again) so Rockoon reliably
    picks up the desired Job/script/image instead of ignoring a replace that looks unchanged to Helm.
    """
    co = custom_objects_api(kubeconfig, context)
    obj = k8s_osdpl.get_osdpl(co, namespace, osdpl_name, version=api_version)
    spec = obj.get("spec") or {}
    plan = k8s_osdpl.plan_merge_json(spec, mode, tempest_args, tempest_image)
    if dry_run:
        extra: dict = {"dry_run": True, "plan": json.loads(plan)}
        if force_rerun and k8s_osdpl.tempest_feature_enabled(spec):
            extra["force_rerun_would"] = (
                "Strip tempest from features.services and spec.services.tempest, replace OSDPL, "
                f"wait up to {force_rerun_wait_seconds}s for no pods named "
                f"{DEFAULT_TEMPEST_POD_PREFIX}*, then merge+replace with requested mode/image/args."
            )
        elif force_rerun:
            extra["force_rerun_note"] = "Tempest not currently enabled; would single-step apply only."
        return json.dumps(extra, indent=2)

    v1 = core_v1_api(kubeconfig, context)
    strip_ok: bool | None = None
    if force_rerun and k8s_osdpl.tempest_feature_enabled(spec):
        stripped = k8s_osdpl.strip_tempest_from_osdpl_spec(spec)
        k8s_osdpl.replace_osdpl_spec(co, namespace, osdpl_name, stripped, version=api_version)
        strip_ok = wait_until_no_pod_name_prefix(
            v1,
            namespace,
            DEFAULT_TEMPEST_POD_PREFIX,
            timeout_seconds=force_rerun_wait_seconds,
        )
        obj = k8s_osdpl.get_osdpl(co, namespace, osdpl_name, version=api_version)
        spec = obj.get("spec") or {}

    new_spec = k8s_osdpl.merge_tempest_into_osdpl_spec(
        spec,
        mode=mode,
        tempest_args=tempest_args,
        tempest_image=tempest_image,
    )
    out = k8s_osdpl.replace_osdpl_spec(co, namespace, osdpl_name, new_spec, version=api_version)
    payload = {
        "applied": True,
        "name": out.get("metadata", {}).get("name"),
        "resourceVersion": out.get("metadata", {}).get("resourceVersion"),
        "summary_after": k8s_osdpl.osdpl_spec_summary(out.get("spec") or {}),
    }
    if force_rerun:
        payload["force_rerun"] = True
        if strip_ok is not None:
            payload["old_pods_cleared"] = strip_ok
        if strip_ok is False:
            payload["warning"] = (
                f"Timed out waiting {force_rerun_wait_seconds}s for old "
                f"{DEFAULT_TEMPEST_POD_PREFIX}* pods to disappear; re-apply still attempted."
            )
    return json.dumps(payload, indent=2)


@mcp.tool()
def tempest_wait_running(
    namespace: Annotated[str, "Kubernetes namespace"] = "openstack",
    kubeconfig: Annotated[str | None, "Path to kubeconfig file"] = None,
    context: Annotated[str | None, "kubectl context name"] = None,
    pod_name_prefix: Annotated[str, "Pod name prefix to match"] = "openstack-tempest-run-tests",
    timeout_seconds: Annotated[int, "Max wait time"] = 600,
) -> str:
    """Wait until a tempest run-tests pod is Running and Ready; returns pod name as JSON."""
    v1 = core_v1_api(kubeconfig, context)
    pod = wait_tempest_run_pod_ready(
        v1,
        namespace=namespace,
        name_prefix=pod_name_prefix,
        timeout_seconds=timeout_seconds,
    )
    return json.dumps({"pod": pod, "namespace": namespace, "ready": True}, indent=2)


@mcp.tool()
def tempest_fetch_latest_logs(
    local_destination_dir: Annotated[str, "Existing or creatable local directory for artifacts"],
    pod_name: Annotated[
        str | None,
        "Tempest run-tests pod name; omit or empty to auto-pick Running+Ready or newest Succeeded/Failed",
    ] = None,
    namespace: Annotated[str, "Kubernetes namespace"] = "openstack",
    kubeconfig: Annotated[str | None, "Path to kubeconfig file"] = None,
    context: Annotated[str | None, "kubectl context name"] = None,
    container: Annotated[str, "Container name in the pod"] = k8s_osdpl.DEFAULT_TEMPEST_CONTAINER,
    pod_name_prefix: Annotated[str, "Prefix when resolving pod_name automatically"] = DEFAULT_TEMPEST_POD_PREFIX,
) -> str:
    """
    Fetch Tempest artifacts: for **Running** pods, copy the newest ``/var/lib/tempest/data/<ts>/``
    via ``kubectl cp`` when exec is allowed. For **Succeeded** / **Failed** pods (no exec), writes
    **full** container logs via ``kubectl logs --tail=-1`` to ``tempest_pod_logs.txt``. If copy fails
    while the pod is still running, falls back to ``tempest_fallback_logs.txt`` (full logs).
    """
    dest = Path(local_destination_dir).expanduser()
    dest.mkdir(parents=True, exist_ok=True)
    v1 = core_v1_api(kubeconfig, context)
    resolved = (pod_name or "").strip()
    phase = ""
    if not resolved:
        found = find_tempest_run_pod(v1, namespace, pod_name_prefix)
        if not found:
            return json.dumps(
                {
                    "ok": False,
                    "error": f"No pod matching prefix {pod_name_prefix!r} in {namespace!r}",
                },
                indent=2,
            )
        resolved, phase = found
    else:
        read = read_pod_phase(v1, namespace, resolved)
        if read is not None:
            phase = read

    terminal = phase in ("Succeeded", "Failed")

    def dump_full_logs(filename: str, *, timeout_seconds: int = 900) -> tuple[int, Path, str]:
        rc, out, err = k8s_osdpl.kubectl_logs(
            kubeconfig,
            context,
            namespace,
            resolved,
            container=container,
            all_lines=True,
            timeout_seconds=timeout_seconds,
        )
        path = dest / filename
        body = (out or "") + (("\n" + err) if err else "")
        path.write_text(body, encoding="utf-8")
        return rc, path, body

    if terminal:
        rc, path, body = dump_full_logs("tempest_pod_logs.txt")
        ok = rc == 0 and len(body.strip()) > 0
        return json.dumps(
            {
                "ok": ok,
                "method": "kubectl_logs",
                "reason": "Pod is terminal; exec/cp are not available on Succeeded/Failed pods",
                "pod": resolved,
                "pod_phase": phase,
                "local_file": str(path),
                "kubectl_logs_rc": rc,
                "bytes_written": path.stat().st_size if path.exists() else 0,
            },
            indent=2,
        )

    remote_dir = k8s_osdpl.kubectl_exec_latest_data_dir(
        kubeconfig, context, namespace, resolved, container=container
    )
    if remote_dir:
        sub = dest / os.path.basename(remote_dir.rstrip("/"))
        sub.mkdir(parents=True, exist_ok=True)
        proc = k8s_osdpl.kubectl_cp_remote_dir_to_local(
            kubeconfig,
            context,
            namespace,
            resolved,
            remote_dir.rstrip("/"),
            str(sub),
            container=container,
        )
        if proc.returncode == 0:
            return json.dumps(
                {
                    "ok": True,
                    "method": "kubectl_cp",
                    "pod": resolved,
                    "pod_phase": phase or None,
                    "remote_dir": remote_dir,
                    "local_dir": str(sub),
                },
                indent=2,
            )
        cp_err = proc.stderr or proc.stdout or ""
    else:
        cp_err = "could not resolve latest /var/lib/tempest/data/*/ on pod (exec failed or no data dir)"

    rc, path, body = dump_full_logs("tempest_fallback_logs.txt")
    ok = rc == 0 and len(body.strip()) > 0
    return json.dumps(
        {
            "ok": ok,
            "method": "kubectl_logs_fallback",
            "pod": resolved,
            "pod_phase": phase or None,
            "warning": cp_err,
            "fallback_logs_file": str(path),
            "kubectl_logs_rc": rc,
            "bytes_written": path.stat().st_size if path.exists() else 0,
        },
        indent=2,
    )
