---
name: propagate-interface-change
description: Propagate an AIoT semantic or transport interface change across firmware, Device Contract, IoTDA, Gateway, Cangjie Agent, Harmony, tests, and registries. Use when a property, command, event, schema, topic mapping, HTTP/SSE contract, or adapter signature changes.
---

# Propagate an interface change

1. Capture the repository baseline, then identify the canonical semantic source and list every producer, translator, validator and consumer. Use `engineering/registry/interfaces.yaml` as a starting map but compare every affected claim with current code and record source consistency.
2. Decide whether the change is backward compatible. Do not silently broaden frozen Contract `0.1-rc1`; version or use an explicit profile/union when existing required shapes cannot express the new device.
3. Include identity and topology semantics in propagation. Changing `logical_device_id` binding, cloud representation, direct IoTDA versus SLE, T/G roles or bridge attribution affects manifests, routing, state partitioning and acceptance tests even if the payload fields are unchanged.
4. Update the canonical contract and Schema first, then firmware encoding/decoding, IoTDA product/service model and routing, Gateway ingestion/state/API, Agent models/Adapter/Tools, Harmony transport/model, and layer-specific tests as applicable.
5. Exact IoTDA model application is product-wide replacement and can remove fields or commands from every device on that product. Before an R3 step becomes ready, record the product/service matrix, exact manifest, full affected-device set, diff and verified compatibility. Planning or editing the manifest is not authorization to apply it.
6. Huawei Cloud device registration is a semantic interface change, not just an inventory operation. Propagate the cloud device ID/name, logical-device mapping, credentials source, Gateway config schema, state store partition, command target selection and readback strategy together; never register a cloud device without recording how Gateway will address it and how failures are cleaned up.
7. For multi-device changes, verify state, event, command, failure and cloud-mapping isolation. SLE additionally requires sample attribution to the T logical device and conservative behavior for T/G disconnect, duplicate and out-of-order frames.
8. Keep old and new names only when a documented compatibility boundary requires both. Remove a conflict from the Interface Catalog only after current sources conform and tests prove the mapping.
9. Run the Harness validator plus contract, Gateway, Agent and UI checks for the layers changed. Report any untested downstream consumer as `PARTIAL` or `UNKNOWN`.
