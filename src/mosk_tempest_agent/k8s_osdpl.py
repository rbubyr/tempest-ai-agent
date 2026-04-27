"""OpenStackDeployment (OSDPL) spec merge and apply for Tempest."""

from __future__ import annotations

import copy
import json
import os
import subprocess
from typing import Any

from kubernetes.client import CustomObjectsApi

OSDPL_GROUP = "lcm.mirantis.com"
OSDPL_PLURAL = "openstackdeployments"
OSDPL_VERSION_DEFAULT = "v1alpha1"

SLEEP_SCRIPT = "sleep infinity\n"

DEFAULT_TEMPEST_CONTAINER = "tempest-run-tests"


def _deepcopy_spec(spec: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(spec) if spec else {}


def tempest_feature_enabled(spec: dict[str, Any]) -> bool:
    """True if ``tempest`` is listed under ``spec.features.services``."""
    features = spec.get("features") or {}
    services = features.get("services")
    return isinstance(services, list) and "tempest" in services


def strip_tempest_from_osdpl_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """
    Return a new spec with Tempest disabled per Rockoon docs (feature off + service removed).

    Used to force a new Tempest Job when re-applying identical ``conf.script`` / image values.
    """
    s = _deepcopy_spec(spec)
    features = s.setdefault("features", {})
    services = features.get("services")
    if isinstance(services, list):
        features["services"] = [x for x in services if x != "tempest"]
    top = s.get("services")
    if isinstance(top, dict) and "tempest" in top:
        del top["tempest"]
    return s


def ensure_tempest_in_features_services(spec: dict[str, Any]) -> None:
    """Mutate spec: ensure spec.features.services contains 'tempest' once."""
    spec.setdefault("features", {})
    features = spec["features"]
    services = features.get("services")
    if services is None:
        features["services"] = ["tempest"]
        return
    if not isinstance(services, list):
        raise ValueError("spec.features.services must be a list when present")
    if "tempest" not in services:
        features["services"] = list(services) + ["tempest"]


def _clear_tempest_run_tests_image_from_values(values: dict[str, Any]) -> None:
    """
    Remove chart image override so Rockoon uses the default ``tempest_run_tests`` tag.

    Drops ``values.images.tags.tempest_run_tests`` entirely; prunes empty ``tags`` / ``images``.
    """
    images = values.get("images")
    if not isinstance(images, dict):
        return
    tags = images.get("tags")
    if isinstance(tags, dict) and "tempest_run_tests" in tags:
        del tags["tempest_run_tests"]
    if isinstance(tags, dict) and len(tags) == 0:
        del images["tags"]
    if len(images) == 0:
        del values["images"]


def set_tempest_service_overlay(
    spec: dict[str, Any],
    script: str,
    tempest_image: str | None = None,
) -> None:
    """Mutate spec: set spec.services.tempest.tempest.values.conf.script and optional image."""
    spec.setdefault("services", {})
    tempest = spec["services"].setdefault("tempest", {})
    inner = tempest.setdefault("tempest", {})
    values = inner.setdefault("values", {})
    conf = values.setdefault("conf", {})
    conf["script"] = script
    if tempest_image and str(tempest_image).strip():
        images = values.setdefault("images", {})
        tags = images.setdefault("tags", {})
        tags["tempest_run_tests"] = str(tempest_image).strip()
    else:
        _clear_tempest_run_tests_image_from_values(values)


def build_run_script(tempest_args: str) -> str:
    """Shell body passed to conf.script for mode=run (wrapped by chart run-tests.sh)."""
    args = (tempest_args or "").strip()
    if not args:
        args = "--smoke"
    return f"""set -exo pipefail
tempest run --config-file /etc/tempest/tempest.conf {args}
"""


def merge_tempest_into_osdpl_spec(
    spec: dict[str, Any],
    mode: str,
    tempest_args: str | None = None,
    tempest_image: str | None = None,
) -> dict[str, Any]:
    """
    Return a new spec dict with Tempest feature + service overlay applied.

    mode: 'sleep' | 'run'
    ``tempest_image``: when set, writes ``images.tags.tempest_run_tests``. When omitted or blank,
    removes that tag (and prunes empty ``tags`` / ``images``) so Rockoon uses the chart default.
    """
    merged = _deepcopy_spec(spec)
    ensure_tempest_in_features_services(merged)
    if mode == "sleep":
        set_tempest_service_overlay(merged, SLEEP_SCRIPT, tempest_image)
    elif mode == "run":
        set_tempest_service_overlay(merged, build_run_script(tempest_args or ""), tempest_image)
    else:
        raise ValueError("mode must be 'sleep' or 'run'")
    return merged


def get_osdpl(
    api: CustomObjectsApi,
    namespace: str,
    name: str,
    version: str = OSDPL_VERSION_DEFAULT,
) -> dict[str, Any]:
    return api.get_namespaced_custom_object(
        OSDPL_GROUP,
        version,
        namespace,
        OSDPL_PLURAL,
        name,
    )


def replace_osdpl_spec(
    api: CustomObjectsApi,
    namespace: str,
    name: str,
    new_spec: dict[str, Any],
    version: str = OSDPL_VERSION_DEFAULT,
) -> dict[str, Any]:
    obj = get_osdpl(api, namespace, name, version=version)
    obj["spec"] = new_spec
    return api.replace_namespaced_custom_object(
        OSDPL_GROUP,
        version,
        namespace,
        OSDPL_PLURAL,
        name,
        body=obj,
    )


def osdpl_spec_summary(spec: dict[str, Any]) -> dict[str, Any]:
    """Small JSON-serializable view for tools / dry-run."""
    features = spec.get("features") or {}
    services = (spec.get("services") or {}).get("tempest") or {}
    inner = services.get("tempest") or {}
    values = inner.get("values") or {}
    conf = values.get("conf") or {}
    script = conf.get("script")
    tags = ((values.get("images") or {}).get("tags") or {})
    return {
        "features_services": features.get("services"),
        "tempest_script_preview": (script[:500] + "…") if isinstance(script, str) and len(script) > 500 else script,
        "tempest_run_tests_image": tags.get("tempest_run_tests"),
    }


def _kubectl_base(kubeconfig: str | None, context: str | None) -> list[str]:
    cmd = ["kubectl"]
    if context:
        cmd.extend(["--context", context])
    if kubeconfig:
        cmd.extend(["--kubeconfig", kubeconfig])
    return cmd


def kubectl_exec_latest_data_dir(
    kubeconfig: str | None,
    context: str | None,
    namespace: str,
    pod: str,
    container: str = DEFAULT_TEMPEST_CONTAINER,
) -> str | None:
    """Return remote path like /var/lib/tempest/data/20260101_120000 or None."""
    base = _kubectl_base(kubeconfig, context)
    sh = (
        "d=$(ls -td /var/lib/tempest/data/*/ 2>/dev/null | head -1); "
        "if [ -n \"$d\" ]; then echo -n \"$d\"; fi"
    )
    cmd = [
        *base,
        "exec",
        "-n",
        namespace,
        pod,
        "-c",
        container,
        "--",
        "sh",
        "-c",
        sh,
    ]
    env = os.environ.copy()
    if kubeconfig:
        env["KUBECONFIG"] = kubeconfig
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=120)
    if proc.returncode != 0:
        return None
    path = (proc.stdout or "").strip()
    return path or None


def kubectl_cp_remote_dir_to_local(
    kubeconfig: str | None,
    context: str | None,
    namespace: str,
    pod: str,
    remote_dir: str,
    local_target_dir: str,
    container: str = DEFAULT_TEMPEST_CONTAINER,
) -> subprocess.CompletedProcess:
    """
    Copy a remote directory into an existing local directory.

    Uses ``kubectl cp ns/pod:remote/. localTarget/`` so the contents land under local_target_dir.
    """
    base = _kubectl_base(kubeconfig, context)
    r = remote_dir.rstrip("/") + "/."
    cmd = [
        *base,
        "cp",
        f"{namespace}/{pod}:{r}",
        os.path.join(local_target_dir, ""),
        "-c",
        container,
    ]
    env = os.environ.copy()
    if kubeconfig:
        env["KUBECONFIG"] = kubeconfig
    return subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=600)


def kubectl_logs(
    kubeconfig: str | None,
    context: str | None,
    namespace: str,
    pod: str,
    container: str = DEFAULT_TEMPEST_CONTAINER,
    tail_lines: int | None = None,
    *,
    all_lines: bool = False,
    timeout_seconds: int = 300,
) -> tuple[int, str, str]:
    """
    Run ``kubectl logs``.

    If ``all_lines`` is True, pass ``--tail=-1`` (entire log; requires a recent kubectl).
    Otherwise ``tail_lines`` caps output when set.
    """
    base = _kubectl_base(kubeconfig, context)
    cmd = [*base, "logs", "-n", namespace, pod, "-c", container]
    if all_lines:
        cmd.extend(["--tail", "-1"])
    elif tail_lines:
        cmd.extend(["--tail", str(tail_lines)])
    env = os.environ.copy()
    if kubeconfig:
        env["KUBECONFIG"] = kubeconfig
    proc = subprocess.run(
        cmd, capture_output=True, text=True, env=env, timeout=timeout_seconds
    )
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def plan_merge_json(
    current_spec: dict[str, Any],
    mode: str,
    tempest_args: str | None,
    tempest_image: str | None,
) -> str:
    merged = merge_tempest_into_osdpl_spec(current_spec, mode, tempest_args, tempest_image)
    before = osdpl_spec_summary(current_spec)
    after = osdpl_spec_summary(merged)
    return json.dumps({"before": before, "after": after}, indent=2)
