---
name: inspect-aiot-project
description: Inspect this repository's AIoT facts, device identities, capabilities, interfaces, dependencies, conflicts, and evidence gaps before planning or reviewing device work. Use for status, gap, readiness, or impact questions; it does not implement changes.
---

# Inspect the AIoT project

1. If the user has not supplied a concrete current-turn device or capability goal, return `WAITING_FOR_USER_DEVICE_REQUEST`. Do not classify a target, retrieve target-specific memory, propose hardware or interface candidates, assign an ID, or create any task/Manifest/result file. After a concrete goal exists, look only in `engineering/registry/devices/` for the target's active Device Manifest. Active Manifest absent means `CREATE_DEVICE`; present means `EVOLVE_DEVICE`. A draft under `engineering/examples/`, an `ABSENT` Capability, or a candidate provider name does not establish device existence.
2. Capture `git branch --show-current`, `git rev-parse HEAD`, and `git status --short` before planning. Record the dirty paths and their intersection with the intended scope; preserve unrelated changes. A historical task baseline is evidence about that task and must not later be required to equal the current HEAD.
3. Read `AGENTS.md`, `engineering/README.md`, all Registry files, the active or draft Manifest, `book/CURRENT_STATE.md`, and affected implementation sources. Compare Registry/document claims with current code and record each check as `MATCH`, `DRIFT`, or `UNKNOWN`; current code and fresh evidence outrank stale prose.
4. Separate repository facts, vendor-reference candidates, current observations, conflicts, and missing information. A vendor sample can justify `PARTIAL`, never a verified fact about the user's board.
5. After the user has supplied the concrete task and current facts are known, query only `ACTIVE` records in `engineering/memory/records.yaml` whose modules, layers, keywords and `when` conditions actually match. Never retrieve `CANDIDATE`, `STALE`, `SUPERSEDED` or `INVALIDATED` records. Report each memory ID and the current facts that matched its applicability; unknown applicability means no match.
6. Treat every selected memory as an advisory check, not a current fact. Confirm its evidence source, locator and repository revision still pass `python engineering/scripts/validate_engineering.py`; memory must not fill task facts, override current source, promote a capability or authorize R3/R4 work.
7. Report `asset_id`, repository-assigned `logical_device_id`, its physical `binding_status`, and cloud device mapping separately. `ABSENT` Capability rows have `provider: null`; verified absence is not verified capability behavior.
8. When a new node could connect directly or through SLE, keep `DIRECT_IOTDA` and `SLE_BRIDGE` as candidates until evidence selects one. A selected SLE topology must identify distinct T/G nodes, their per-node change kind, and the T-to-G link.
9. Record cloud representation and product/service strategy separately from physical topology. Reusing a product with exact replacement requires the full affected-device set and compatibility evidence.
10. Run `python engineering/scripts/validate_engineering.py`, then the default read-only `python engineering/scripts/project_doctor.py` when environment readiness matters. Do not add `--hardware` unless hardware inspection is separately in scope.
11. Return classification, baseline, source consistency, known context, applicable memory IDs, gaps, topology/cloud decisions, affected layers, approval gates, multi-device acceptance dimensions, and the highest evidence level actually supported. Keep unresolved values `UNKNOWN`.

This skill is read-only unless the user separately requests an implementation or Harness update.
