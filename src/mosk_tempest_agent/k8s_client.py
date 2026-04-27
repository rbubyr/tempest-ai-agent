"""Build Kubernetes API clients from kubeconfig + optional context."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from kubernetes import client, config

if TYPE_CHECKING:
    from kubernetes.client import ApiClient


def load_api_client(kubeconfig: str | None = None, context: str | None = None) -> ApiClient:
    """Load kubeconfig from path (or KUBECONFIG / default) and optional named context."""
    cfg = client.Configuration()
    kube_path = kubeconfig or os.environ.get("KUBECONFIG")
    if kube_path and kube_path != "":
        config.load_kube_config(
            config_file=kube_path,
            context=context,
            client_configuration=cfg,
        )
    else:
        config.load_kube_config(context=context, client_configuration=cfg)
    return client.ApiClient(cfg)


def custom_objects_api(kubeconfig: str | None = None, context: str | None = None):
    return client.CustomObjectsApi(load_api_client(kubeconfig, context))


def core_v1_api(kubeconfig: str | None = None, context: str | None = None):
    return client.CoreV1Api(load_api_client(kubeconfig, context))
