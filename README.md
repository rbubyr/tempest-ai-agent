# MOSK Tempest agent

Python MCP server for Mirantis MOSK: patch `OpenStackDeployment` (OSDPL) to enable Tempest in **sleep** (debug) or **run** (execute tests) mode, wait for the `openstack-tempest-run-tests-*` pod, and copy Tempest artifacts from `/var/lib/tempest/data/` to your workstation.

## Requirements

- Python 3.10+
- `kubectl` on `PATH` (used for `kubectl cp` / `kubectl exec` / `kubectl logs`)
- A kubeconfig with permission to **get** and **replace** `openstackdeployments.lcm.mirantis.com`, and to **list/get** pods and **exec** into the Tempest pod

## Install

```bash
cd ~/Projects/mosk-tempest-agent
python3 -m venv .venv
source .venv/bin/activate
pip install -U pip
pip install -e .
```

## Cursor MCP

Add to `~/.cursor/mcp.json` (merge with your existing `mcpServers`):

```json
"MOSK Tempest agent": {
  "command": "/Users/rbubyr/Projects/mosk-tempest-agent/.venv/bin/python",
  "args": ["/Users/rbubyr/Projects/mosk-tempest-agent/main.py"],
  "description": "Patch OSDPL for Tempest sleep/run, wait for pod, fetch logs from MOSK"
}
```

Restart Cursor or reload MCP after the first `pip install`.

## Tools

| Tool | Description |
|------|-------------|
| `osdpl_discover_versions` | Read-only: list `openstackdeployments` API versions via the **dynamic client** (pick `api_version` for other tools). |
| `osdpl_get` | Read OSDPL and return a JSON summary of Tempest-related `spec` fields. |
| `osdpl_plan_tempest` | Same inputs as apply (without `dry_run`): JSON **before/after** summary only — no write. |
| `osdpl_apply_tempest` | Idempotently add `tempest` to `spec.features.services`, set `spec.services.tempest.tempest.values.conf.script` (`sleep infinity` or `tempest run ...`). **`tempest_image`**: set to pin `values.images.tags.tempest_run_tests`; omit or pass empty to **remove** that tag (and prune empty `tags` / `images`) so Rockoon uses the **chart default** image. Use `dry_run=true` to preview. **`force_rerun` defaults to `true`**: Rockoon **rerun Tempest** flow (disable `tempest` in features + remove `spec.services.tempest`, wait until `openstack-tempest-run-tests-*` pods disappear, then re-apply) so changes are not ignored. Pass **`force_rerun=false`** only when you want a single merge+replace without toggling the feature. |
| `tempest_wait_running` | Block until a pod named like `openstack-tempest-run-tests-*` is `Running` and `Ready`. |
| `tempest_fetch_latest_logs` | **Running** pods: `kubectl exec` + `kubectl cp` of newest `/var/lib/tempest/data/<ts>/` into `local_destination_dir`. **Succeeded**/**Failed** pods: skips exec/cp (not allowed), writes **full** `kubectl logs --tail=-1` to `tempest_pod_logs.txt`. If copy fails while Running, full logs go to `tempest_fallback_logs.txt`. Omit `pod_name` to auto-pick Running+Ready or newest terminal pod by prefix. |

### Parameters

- **`kubeconfig`**: path to kubeconfig; omit to use default discovery (`KUBECONFIG` or `~/.kube/config`).
- **`context`**: optional kubectl context name.
- **`namespace`**: defaults to `openstack`.
- **`api_version`**: OSDPL CR version; defaults to `v1alpha1` (override if your cluster differs).

### Mode `run` and `tempest_args`

`tempest_args` is appended after:

`tempest run --config-file /etc/tempest/tempest.conf`

Examples:

- `--smoke`
- `--regex 'tempest.api.compute.servers.test_list_servers'`

## Cursor skill

Install the companion skill so the agent knows when to call these tools:

`~/.cursor/skills/mosk-tempest-agent/SKILL.md` (see repo or your home `.cursor/skills` after setup).

## CRD reference

- Group: `lcm.mirantis.com`
- Resource: `openstackdeployments`
- Version: usually `v1alpha1` — confirm with `kubectl api-resources | grep openstackdeployment`

## License

Apache-2.0 (aligns with common OpenStack / Mirantis tooling)
