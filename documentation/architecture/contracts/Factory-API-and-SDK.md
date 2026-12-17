---
id: factory-api-and-sdk
status: observed
sources:
  - environment_setup/azurefactory-cli/src/azurefactory/client.py
  - environment_setup/azurefactory-cli/src/azurefactory/cli.py
  - environment_setup/azurefactory-cli/src/azurefactory/review.py
  - environment_setup/azurefactory-cli/src/azurefactory/operation_results.py
  - environment_setup/azurefactory-cli/src/azurefactory/preflight.py
  - environment_setup/azurefactory-cli/src/azurefactory/workflow_events.py
  - environment_setup/azurefactory-cli/src/azurefactory/esaf.py
  - environment_setup/azurefactory-cli/src/azurefactory/export_package.py
  - environment_setup/azurefactory-cli/readme.md
  - environment_setup/install_config_wizard/readme.md
  - environment_setup/install_config_wizard/api-usage-examples/readme.md
tests:
  - environment_setup/azurefactory-cli/tests/test_client.py
  - environment_setup/azurefactory-cli/tests/test_cli.py
  - environment_setup/azurefactory-cli/tests/test_gateway.py
  - environment_setup/azurefactory-cli/tests/test_reviews.py
  - environment_setup/azurefactory-cli/tests/test_operation_results.py
  - environment_setup/azurefactory-cli/tests/test_preflight.py
  - environment_setup/azurefactory-cli/tests/test_quickstart_examples.py
  - environment_setup/azurefactory-cli/tests/test_workflow_events.py
  - environment_setup/azurefactory-cli/tests/test_esaf_export.py
graph_symbols:
  - environment_setup/azurefactory-cli/src/azurefactory/client.py::class:AzureFactoryClient
reviewed_source: '288d6f6a + d03bc189 teardown review; observed 2026-10-19'
---
# Factory API and SDK

## Observed consumer contract

`AzureFactoryClient` is a standard-library-only HTTP SDK for the existing local Factory API. It exposes health/capability inspection, configuration/catalog prepare/confirm, parameter changes, registered creation workflows, runtime jobs, monitoring and named factory-deletion routes.

`gateway_instances`, `gateway_snapshot` and `gateway_refresh` (CLI `azurefactory gateway list | show | refresh`) read the API's `/api/v1/gateway` AI Gateway Portal routes. These return the same DEMO, native AI Gateway SKU and classic APIM instances and menu enablement that both wizards render. Only a refresh makes the API host read ARM, and it reads with GET only; instance IDs are validated before they reach the request path.

The canonical Tkinter API implementation is external. The documented MAUI build packages that API executable; MAUI is not described as a second REST/provisioning backend. Installed binaries may lag this source. Use the actual host URL/key and capability checks rather than assuming a default listening port or feature version.

Transport validation permits plaintext HTTP only on loopback, rejects URL credentials, redirects and endpoint escapes, and sends the API key in `X-API-Key`. Transport/API authentication is independent from the host's Azure/provider identity and approval to save or deploy.

## Modes and observations

- Known gap, observed 2026-12-17 with a real user; the server source is not in this repository: when
  `POST /api/v1/esaf/init-factory` finds a factory or an open creation workflow from an earlier call in the folder,
  the Factory API resumes it ("was already created in this folder by an earlier call: resuming it", "Resuming
  creation workflow <id> (awaiting-review at minimum-foundation)") and drops a new `creation_request` without an
  event or blocker; the job's `request` echo omitted it. The stored `bootstrap_config` stays in force, and
  `prepare-next`, `start` and `continue` carry only folder and workflow ID, so ESAF offers no route to correct an
  open workflow's settings (for example a guest's `team_member_email`). The SDK `esaf.init_factory` only forwards
  the body and cannot see the stored settings. Required server change: report the differing `bootstrap_config`
  fields (at least `team_member_email`, `team_group_name`, `team_group_id`) as a blocker or event naming the
  supported correction route. Until then the quickstart (`documentation/v2/quickstarts/02-create-factory.md`)
  documents the behavior.
- Local SDK source, observed 2026-11-11: `esaf.export_allowed_projects(factory, project_numbers, *, session=None)`
  and `Session.export_allowed_projects` reuse the configured API connection/folder and call only
  `POST /api/v1/esaf/export-allowed-projects`, without `approved`, jobs or polling. The API owns source validation,
  privacy filtering and ZIP construction. Selectors are canonical catalog keys or UUIDs, at most 128 characters,
  not display names; output names the catalog key. Export accepts 1–200 unique existing project numbers `000`–`999`,
  including registered `000`; it does not change or reuse new-project creation restrictions.
  `EsafExportPackage` validates the v1 envelope, canonical base64,
  safe filenames/entries, archive integrity, selected projects, exact project-lock metadata, and compressed/expanded
  bounds; `save(destination)` is explicit and refuses overwrites. Project-lock is a local selection restriction,
  not an Azure permission grant. Unsupported hosts fail without local packaging or deployment fallback.
  Isolated fake-HTTP tests establish the client contract only, not installed-host support.
- Catalog/configuration confirmation can return a saved catalog with no runtime job.
- Scoped settings have thin convenience entry points:
  `AzureFactoryClient.catalog_settings_prepare` and CLI
  `catalog configure-settings`. Both use the existing `configure-settings`
  catalog action and separate catalog confirmation; they do not copy server
  editable-key/default rules or provision resources. Successful previews must
  acknowledge configuration-only mode, exact factory/scale/project selectors
  and source revision. The `catalog-settings` review receipt retains the exact
  supplied replacements. Omitted fields remain unchanged; selecting a scale
  with a project does not make shared project settings environment-specific.
  Disabling flags does not authorize deletion. Unknown installed-host fields
  are rejected by that host, without translating names or falling back.
- Project preparation can explicitly request `scale_set_id: latest-successful`
  per environment. The shared API resolves and freezes the exact UUID using
  recorded verified runtime evidence and eligibility constraints; SDK/CLI never
  sort local catalog entries or infer success from saved configuration. The
  selector creates neither infrastructure nor a promotion snapshot. Explicit
  UUID placement behavior is unchanged; old APIs reject unsupported selectors.
  Client review checks bind `resolved_placements` to the exact factory, scale
  scope and project placements before accepting an automatic-selection receipt.
  They do not reproduce server eligibility/ranking or verify live Azure state.
- Registered Full bootstrap is server-owned; clients prepare, approve, observe and explicitly continue supported paused stages.
- Runtime prepare is not runtime execution.
- Poll/watch status is observation; a timeout does not cancel the underlying job or justify reconfirmation.
- Legacy `execution_result` explicitly limits completion to the local script:
  `submitted` is a zero script exit, not provider success; `deployment_verified`
  remains false. The SDK conservatively interprets older status-only replies
  but rejects contradictory acknowledgements. `--wait` and exit code zero do
  not turn local completion into deployed-state evidence.
- Review receipts bind request/preview/scope and expiry; they are not signed
  approvals, provider success receipts or permission to retry uncertain writes.
- Named deletion capability and `can_execute`/retention evidence are required; no fallback to direct shell deletion.
- Whole-factory review accepts two server plan contracts: `ordered-project-pipelines-v1` and, for a never-enrolled
  bootstrap draft, `bootstrap-operator-teardown-v1`. The SDK/CLI recheck the teardown plan: one `unlink-hub` and one
  `operator-teardown` stage per scale set, hub links only inside a protected connectivity hub and pointing at this
  factory's VNets, teardown deletions inside the frozen groups and never touching the hub, and an unchanged hash.
- Named whole-factory reviews must declare a server-owned retention policy
  matching the frozen ordered-pipeline plan. The SDK validator and CLI reject
  missing/conflicting policy or selective retention that the whole-group runtime
  cannot execute. External retained inventory does not prove live preservation.

Agent and MCP adapters consume this client. They do not start or silently upgrade an unavailable API and must report missing endpoints/capabilities as blockers.

External Tkinter/MAUI implementation details are documentation-backed boundaries only in this review. No external checkout or running desktop application was verified.

See [[System-Context]], [[Reviewed-Operations]], [[Packaging-and-Release]], [[MCP-Boundary]], [[Bootstrap-and-Layouts]], [[Lifecycle-Function]] and [[Index]].

Authority: [SDK and commands](../../../environment_setup/azurefactory-cli/readme.md), [runnable API scenarios](../../../environment_setup/install_config_wizard/api-usage-examples/readme.md), [desktop distribution](../../../environment_setup/install_config_wizard/readme.md).
