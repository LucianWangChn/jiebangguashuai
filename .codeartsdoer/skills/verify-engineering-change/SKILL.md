---
name: verify-engineering-change
description: Verify an AIoT engineering change or completion claim against repository schemas, builds, software tests, cloud readback, device boot, physical behavior, and end-to-end evidence. Use for acceptance, regression, readiness, or evidence review rather than feature implementation.
---

# Verify an engineering change

1. Read the EngineeringTask and EngineeringResult, including `execution_mode`, target device, requested capabilities, resolved classification, historical repository baseline, source-consistency checks, changed Manifest/Registry entries, structured topology/cloud snapshots, acceptance matrix, side effects and authorization evidence. Treat the first failing layer as authoritative.
2. Verify that the task was classified from the active Manifest set: absent target for `CREATE_DEVICE`, present target for `EVOLVE_DEVICE`. Drafts and `ABSENT` Capability rows do not establish existence.
3. Compare the actual change with the captured baseline and dirty-scope overlap, but never require a historical baseline commit to equal the current HEAD. Preserve and report pre-existing changes separately from task changes.
4. Recheck affected Registry and document claims against current source. Blocking `DRIFT` or `UNKNOWN` prevents an apply/completion claim until reconciled; do not accept a structurally valid but semantically stale Registry.
5. Always run `python engineering/scripts/validate_engineering.py`. Run `python engineering/scripts/project_doctor.py` when dependency readiness matters; do not use `--hardware` unless hardware access is explicitly in scope.
6. Use `book/ROADMAP.md` as the canonical E0-E5 definition, then verify only the relevant ladder: static/schema, build, software tests, cloud readback, device boot, physical behavior, full E2E. A pass at one level cannot satisfy a later level.
7. Verify each applicable multi-device matrix row independently. A subject device must not alter the listed unaffected devices. For SLE, also verify T/G attribution and link-failure isolation.
8. Cloud reads require configured external credentials but no write permission. Exact-model replacement must match its product/service plan and affected devices. A recorded `CLOUD_MUTATION` requires structured, current-run R3 evidence and a non-`NOT_RUN` cloud check; `FLASH` or `PHYSICAL_INTERACTION` requires equivalent R4 evidence and a non-`NOT_RUN` physical check. Authorization records contain scope and provenance, never credentials.
9. For `PLAN_ONLY`, verify classification, baseline, source consistency, gap list, draft Manifest, topology/cloud unknown boundaries, impact and acceptance plan, plus the absence of `COMPLETED`, R3/R4 side effects, completed R1-R4 actions or `PASS/FAIL` matrix claims.
10. Accept `COMPLETED` only when build, test, software, cloud, physical and every acceptance row are `PASS` or `NOT_APPLICABLE`, the matrix has at least one row, at least one check is genuinely `PASS`, no requested capability is missing from `capabilities_after`, and no blocking unknown remains. `NOT_RUN`, `PARTIAL`, `UNKNOWN` or `FAIL` cannot be hidden by one synthetic pass.
11. Record commands, exit codes and evidence paths without secrets. Return `PASS`, `FAIL`, `PARTIAL`, `UNKNOWN`, `NOT_APPLICABLE` or `NOT_RUN`; never convert timeout, missing evidence or accepted requests into success.
12. If the task exposed a non-obvious problem whose root cause and resolution are now verified, invoke the `record-engineering-memory` workflow to deduplicate and capture it with narrow applicability. Routine success, raw failure output, speculative diagnosis and task-specific device facts are not Engineering Memory.
