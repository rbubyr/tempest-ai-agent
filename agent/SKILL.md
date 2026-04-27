---
name: mosk-tempest-agent
description: >-
  Controls MOSK Tempest via OpenStackDeployment (OSDPL) patches using kubeconfig,
  waits for the openstack-tempest-run-tests pod, and fetches run artifacts locally.
  Use when the user mentions MOSK, OSDPL, OpenStackDeployment, lcm.mirantis.com,
  tempest pod, sleep infinity tempest, run tempest tests on cluster, or kubeconfig
  context for OpenStack QA.
---

# MOSK Tempest agent

## When to use

Apply this skill whenever the user wants to:

- Enable or reconfigure **Tempest** on a MOSK cluster by editing **`OpenStackDeployment`** (`openstackdeployments.lcm.mirantis.com`).
- Run the **tempest-run-tests** workload in **sleep** mode for manual `kubectl exec` debugging.
- Run **in-cluster** Tempest (`tempest run …`) and bring **logs / data** back to the laptop.
- Override the **`tempest_run_tests`** container image for a custom Tempest build.

Use the **MOSK Tempest agent** MCP tools (`osdpl_discover_versions`, `osdpl_get`, `osdpl_plan_tempest`, `osdpl_apply_tempest`, `tempest_wait_running`, `tempest_fetch_latest_logs`). Do not hand-edit YAML in chat as the primary path; use tools unless the user insists on a raw manifest.

## Defaults

| Parameter | Default | Notes |
|-----------|---------|--------|
| `namespace` | `openstack` | MOSK OpenStack namespace. |
| `osdpl_name` | Ask if missing | Often `openstack` or cluster-specific. |
| `kubeconfig` | unset | Uses `KUBECONFIG` or `~/.kube/config`. |
| `context` | unset | Pass when multiple contexts exist. |
| `api_version` | `v1alpha1` | Call **`osdpl_discover_versions`** if unsure; override when CRD served version differs. |

Always state **context**, **namespace**, and **osdpl_name** before mutating the cluster.

## Mode A — Sleep / debug pod

User intent: keep Tempest job pod alive, no test run.

1. **`osdpl_get`** — confirm current `features.services` and any existing Tempest `conf.script`.
2. **`osdpl_plan_tempest`** or **`osdpl_apply_tempest`** with `dry_run=true` — preview the merge (no write).
3. **`osdpl_apply_tempest`** with `mode="sleep"`, optional `tempest_image`, and `dry_run=false` when approved.
4. **`tempest_wait_running`** — wait until `openstack-tempest-run-tests-*` is `Running` and `Ready`; report the **pod name** to the user.
5. Suggest: `kubectl exec -n <namespace> <pod> -c tempest-run-tests -it -- bash`

## Mode B — Run tests and save results locally

User intent: execute Tempest in the pod; store outputs on disk.

1. Same as mode A for **`osdpl_get`** (optional) and **`osdpl_apply_tempest`** with `mode="run"`.
2. Set **`tempest_args`** to everything after `--config-file /etc/tempest/tempest.conf`, for example:

   - Full smoke: `--smoke`
   - Single test: `--regex 'tempest.api.compute.servers.test_list_servers.ListServersTestJSON.test_list_servers'`
   - Multiple tests: pass a single `--regex` pattern that matches several IDs, or run separate invocations per user request.

3. Optional **`tempest_image`** — same as mode A.
4. **`tempest_wait_running`** — pod becomes Ready **when the container starts**; for long suites the pod stays Running until the script exits. If the user needs notification only when tests **finish**, explain that the pod will stay Running until Tempest completes, then may restart or complete depending on Job policy; they can poll `kubectl get pod` or re-run **`tempest_fetch_latest_logs`** after completion.
5. **`tempest_fetch_latest_logs`** with `local_destination_dir` set to an absolute path the user chooses (e.g. `~/mosk-artifacts/run-20260223`). Omit **`pod_name`** after the job finishes to pick the newest **Succeeded**/**Failed** pod, or pass an explicit pod name. For **terminal** pods the tool writes **full** container logs to **`tempest_pod_logs.txt`** (exec/cp are impossible on Succeeded/Failed). For **Running** pods it copies the newest `/var/lib/tempest/data/<timestamp>/`; if copy fails, full logs go to **`tempest_fallback_logs.txt`**.

## Custom Tempest image

When the user supplies a full image reference, pass it as **`tempest_image`**. It is written to:

`spec.services.tempest.tempest.values.images.tags.tempest_run_tests`

When **`tempest_image`** is omitted or empty, that **`tempest_run_tests`** tag is **removed** from the OSDPL (empty **`tags`** / **`images`** are pruned) so Rockoon applies the **chart default** image — not “keep whatever was there before.”

## `force_rerun` (default on)

Rockoon can **ignore** a plain OSDPL replace when Helm sees **no effective change** to the Tempest workload, so the **`openstack-tempest-run-tests`** Job may not roll even when you expect it to.

**`osdpl_apply_tempest`** therefore defaults **`force_rerun` to `true`**. When Tempest is already enabled, each apply (unless you pass **`force_rerun=false`**) runs the Mirantis/Rockoon sequence:

1. Remove **`tempest`** from **`spec.features.services`** and delete **`spec.services.tempest`**, then replace the OSDPL.
2. Wait (default **1800s**, overridable via **`force_rerun_wait_seconds`**) until no pod name starts with **`openstack-tempest-run-tests`**.
3. Merge and replace again with the requested **`mode`**, **`tempest_image`**, **`tempest_args`** (new Job).

Use **`force_rerun=false`** only for a **lighter** single merge+replace when you accept that Rockoon might not recreate the Job.

Preview strip/wait with **`dry_run=true`**: response includes **`force_rerun_would`** when Tempest is enabled.

## Safety

- Prefer **`dry_run=true`** on the first **`osdpl_apply_tempest`** for unfamiliar clusters.
- Never assume `osdpl_name`; confirm with **`osdpl_get`** or the user.
- Default **`force_rerun`** toggles Tempest off and on — **disruptive** but avoids ignored applies. **`force_rerun=false`** is idempotent merge-only (no duplicate `tempest` in `features.services`) when you explicitly want that.

## Tool sequence cheat sheet

| Goal | Tools |
|------|--------|
| Preview only | `osdpl_plan_tempest` or `osdpl_apply_tempest` (`dry_run=true`) |
| Sleep pod | `osdpl_apply_tempest` (`mode=sleep`; default **`force_rerun`**) → `tempest_wait_running` |
| Run tests + local artifacts | `osdpl_apply_tempest` (`mode=run`, `tempest_args=…`) → `tempest_wait_running` (optional if pod already there) → wait for user or poll until job done → `tempest_fetch_latest_logs` |
| Lighter apply (may not roll Job) | `osdpl_apply_tempest` (…, **`force_rerun=false`**) |

## Prerequisites

- **`kubectl`** on PATH for copy/exec/logs.
- RBAC: get/replace OSDPL, list/get pods, exec into `tempest-run-tests` container.
