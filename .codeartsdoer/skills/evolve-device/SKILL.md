---
name: evolve-device
description: Plan or implement a capability change to an AIoT device that already has a Device Manifest. Use for adding, removing, or changing sensors, actuators, behavior, transport, commands, or exposed Agent capabilities on an existing node.
---

# Evolve a device

1. Start only after the user supplies a concrete current-turn evolution goal. Until then return `WAITING_FOR_USER_DEVICE_REQUEST`; do not infer a target or capability from repository history, retrieve target-specific memory, or pre-seed a change. Run classification first and continue only when the target has an active Manifest in `engineering/registry/devices/`. If it is absent, return to `CREATE_DEVICE`; a Capability provider name, memory or draft Manifest cannot substitute for the active record. Bind `book/project.json.active_task` with the current `task_id` and repository-relative `task_path`; it must identify the sole current `engineering/examples/**/*.task.yaml` before any related fixture is saved.
2. Capture the repository baseline and compare affected Registry/document claims with current implementation. Record dirty overlap and source consistency before editing; unresolved blocking drift prevents apply mode from treating the old description as a safe baseline.
3. Load the target Manifest and save the explicit structured `capabilities_before` / `capabilities_after` snapshots required by `engineering/schemas/engineering-task.schema.json`. Each snapshot records lifecycle, provider, interface definition and verification evidence. `ABSENT` Capability rows use `provider: null`; a target provider is assigned only when implementation evidence exists, and the two snapshots must contain an observable change.
4. Distinguish a device-local change from a semantic interface or topology change. If fields, commands, events, URLs, adapter signatures, cloud mappings, direct-cloud mode or T/G roles change, apply the cross-layer propagation workflow.
5. For each topology node record whether it is evolved, newly created or unchanged. A primary `EVOLVE_DEVICE` task may include a related new bridge node, but the related node still needs its own Manifest draft and identity facts.
6. Treat cloud model changes as product/service decisions, not device-local field edits. Exact replacement on a reused product requires every affected device and verified compatibility evidence.
7. Preserve existing verified behavior unless explicitly removed. For multi-device scope, plan state, event, command, failure and cloud-mapping isolation; selected SLE also needs attribution and link-failure rows.
8. In `PLAN_ONLY`, produce only classification, baseline, source consistency, capability diff, missing information, topology/cloud decisions, impact, ordered plan and acceptance matrix. In apply mode, respect R1-R4 gates and never infer permission for cloud or physical actions.
9. Do not mark a capability `CURRENT` or behavior `VERIFIED` from source code or a successful build alone. Update Manifest and Registry at the evidence level actually reached.
10. Run `python engineering/scripts/validate_engineering.py` after Registry or Harness changes, followed by the smallest module tests that exercise the changed behavior.
