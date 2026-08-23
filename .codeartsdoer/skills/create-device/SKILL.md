---
name: create-device
description: Plan or implement adding a new physical AIoT node to this repository, including its manifest, capability gaps, cross-layer impact, approval gates, and evidence. Use only when the target physical device does not already have a Device Manifest.
---

# Create a device

1. Start only after the user supplies a concrete current-turn device goal. Until then return `WAITING_FOR_USER_DEVICE_REQUEST`; do not infer the next device from repository history, retrieve target-specific memory, assign an ID, or pre-create a task-specific draft. Run the classification portion of `inspect-aiot-project`, and continue only when the target has no active Manifest in `engineering/registry/devices/`; templates, memories and `ABSENT` Capability rows do not count. Bind `book/project.json.active_task` with the current `task_id` and repository-relative `task_path`; it must identify the sole current `engineering/examples/**/*.task.yaml`. Then save the resolved classification and repository baseline in that task before any related Manifest or result fixture.
2. Start from `engineering/templates/create-device.yaml`. Draft a Manifest with a repository-assigned `logical_device_id`, explicit `binding_status`, and fact objects for asset, firmware, contract and cloud identifiers. A draft ID may be verified as a repository assignment while remaining physically `UNBOUND`.
3. Record confirmed facts as `VERIFIED`, reference-derived candidates as `PARTIAL`, and unobserved revision, wiring, bus, address, live port or cloud identity as null `UNKNOWN`; never use the string `UNKNOWN` as a critical identifier. Engineering Memory may suggest what to check, but it cannot supply any of these facts.
4. Resolve the topology before implementation. `DIRECT_IOTDA` requires a direct node; `SLE_BRIDGE` requires distinct T/G nodes, a T-to-G SLE link, and a `CREATE_DEVICE`/`EVOLVE_DEVICE`/`UNCHANGED` classification for every node involved.
5. Do not force any heterogeneous or non-lighting node into Device Contract `0.1-rc1`. Choose a compatible contract strategy and separately choose cloud representation: direct device, bridge aggregation, or bridge subdevice.
6. Build a product/service plan before any R3 step. Exact model application is product-wide replacement; reusing a product requires all affected devices, a model diff, and verified compatibility evidence.
7. Add the multi-device acceptance matrix whenever the repository already contains another active device. Cover state, event, command, failure and cloud-mapping isolation; selected SLE also requires attribution and link-failure isolation.
8. In `PLAN_ONLY`, stop after classification, baseline, source consistency, Context, Gap, Manifest draft, topology/cloud decisions, Impact, Plan and acceptance matrix. Do not edit implementation code or perform R2-R4 actions.
9. In apply mode, unresolved blocking source drift or architecture facts keep implementation steps blocked. Cloud mutation is R3; every flash or physical interaction is R4 and needs fresh authorization tied to the exact target and firmware identity.
10. Promote capabilities and Manifest facts only after corresponding evidence exists. Finish with the Harness validator and verification appropriate to the reached evidence gate.
