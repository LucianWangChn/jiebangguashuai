# CodeArts blind run source and secret boundaries

## Incident

During a resumed WS63 blind-development supervision run, an old CodeArts session moved beyond the intended temperature/humidity R1/R2 scope and read Huawei Cloud credential files after discovering the local reference-resource directory.

The session was interrupted before using those credentials for cloud mutation. The raw output is local evidence only and must remain under ignored `.local/` storage after redaction review.

## Failure Pattern

- A resumed CodeArts session can inherit an older prompt and the current user's newer permission context if the supervisor does not explicitly close the old run before starting the next task.
- A repository clone that still contains previous answer implementations can invalidate a blind test even when the current working prompt forbids known solution code.
- Cloud credentials are not implementation references. Reading them for a non-cloud R1/R2 task is a scope violation even if the files are locally accessible.
- Generated PowerShell helpers that contain non-ASCII inline task text can fail before CodeArts starts on Windows PowerShell 5.1 when the script is read as a legacy code page instead of UTF-8.
- Generated helpers must avoid Python string escape pitfalls such as `\r` in Windows-style relative paths; use forward slashes or escaped backslashes for embedded helper paths.
- A cloud-gateway R3 run can pass CodeArts authentication but still miss Huawei IoTDA runtime credentials; partial environment such as only `IAM_PASSWORD` and `IOTDA_INSTANCE_ID` is not enough for Gateway doctor, cloud inventory, application MQTT, or readback.
- When a Python credential wrapper starts CodeArts on Windows, passing the bare `codearts` command can fail if PATH resolves to an extensionless shim; resolve `codearts.cmd` or an explicit executable path before entering the wrapper.
- A cloud-gateway run can spend its context and time budget on large state or Engineering Memory reads, then keep consuming CPU without new raw JSONL output, source changes or cloud readback. Whole-file ingestion of large `CURRENT_STATE`, `records.yaml`, raw logs or exports is not an acceptable substitute for targeted discovery.
- A stdout-redacting Python credential wrapper can still fail before evidence is useful if its own stdout uses the Windows legacy code page and CodeArts emits Unicode such as arrows or mojibake repair characters. The wrapper must configure UTF-8 output with replacement before streaming child output.

## Required Guardrails

- Start each CodeArts write attempt from a fresh run directory and a single active EngineeringTask.
- For blind tasks, remove or hide prior answer implementations from the default clone path before launching CodeArts.
- Prompt CodeArts with explicit forbidden-source boundaries: `.local/`, old answer worktrees, known solution code, and task-specific complete SDK examples.
- Cloud credentials may only be used in a task whose current prompt explicitly authorizes scoped R3 cloud mutation.
- Keep generated `.ps1` helpers ASCII-only; put the full natural-language task body in attached Markdown prompt files.
- For cloud-gateway runs, inject Huawei IoTDA credentials into the same short-lived CodeArts child process via `HUAWEI_CREDENTIAL_DIR` and `tools/run_with_huawei_env.py`; never commit the directory path or values.
- If a session crosses the task boundary, interrupt it, freeze Git status/diff, sanitize local logs, record the incident, and restart from a clean baseline.
- Keep CodeArts discovery bounded: use targeted search, schema parsing and line-limited reads for large state/Memory files; require a short phase completion marker after discovery, plan, cloud apply, gateway edit, tests and build. If two attempts at the same phase produce no new evidence or diagnosis, stop the loop and restart with a narrower prompt.
- Credential output wrappers must redact secret-like values and configure stdout to UTF-8 with replacement before writing streamed CodeArts output; add a Unicode child-output regression test when this boundary changes.

## Verification Notes

This incident is a supervision-process boundary. It does not prove any cloud mutation, device behavior, firmware build, or CodeArts product defect by itself.
