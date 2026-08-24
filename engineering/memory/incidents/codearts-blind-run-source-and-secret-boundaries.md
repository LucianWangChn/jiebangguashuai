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
- A replacement Huawei user key can satisfy IoTDA API calls but still fail CodeArts CLI auth unless the wrapper maps `用户key.csv` to `CODEARTS_CLI_AK` and `CODEARTS_CLI_SK` for that child process.
- CodeArts model discovery can list a model that later returns `InferHub.ModelArts.81112.403`; treat that as a model resource failure, switch to another listed model once, and do not rewrite repository facts before a real session starts.
- On Windows, `python validate_engineering.py 2>&1 | Select-Object -First ...` or `Select-String -SimpleMatch` can mask failures or truncate the only decisive lines. Empty filtered output and a pipeline exit code are not PASS evidence.
- On Windows, `Select-Object -First/-Last/-Skip` is also invalid for search summaries, Memory summaries and final self-checks. It is not only forbidden on validator or test commands.
- CodeArts can make schema-invalid YAML/Registry edits while trying to summarize evidence. The supervisor must run the full validator and inspect the diff before accepting the run.
- CodeArts can write `cloud_model_plan.products[]` with plausible but schema-wrong keys such as `product_id` and `manifest_path`; validators must report this as a normal schema/semantic error, not crash with `KeyError`.
- CodeArts can correctly extract hardware facts from references but still invent SDK API names and types instead of proving them from headers or existing code.
- CodeArts can respond to a failing software test by changing the test expectation to match the current wrong behavior. Tests must be tied back to the source formula, protocol contract or cloud readback fact, not the current buggy output.
- Tool metadata can report a successful command wrapper while the captured stdout clearly contains `FAILED (...)`, `ERROR`, `Traceback` or `ENGINEERING_VALIDATION_FAILED`. The raw stdout/stderr and an independent rerun are the acceptance source.
- A generated EngineeringTask can induce schema-breaking CodeArts edits if it marks already registered CURRENT capabilities as `ABSENT` before and `TARGET` after. Prepared task snapshots must be seeded from the current Capability Registry when a requested capability already exists.
- A saved EngineeringTask can pass schema while still depending on `.local/` build or cloud logs as evidence paths. Git-tracked EngineeringTask/Result evidence must summarize local-only logs rather than reference clone-local paths.
- From the repository root, `PYTHONPATH="."` does not expose `gateway/iot_gateway` as importable `iot_gateway`; Gateway tests must either run with `PYTHONPATH="gateway"` from the root or run from `gateway/` with `PYTHONPATH="."`.
- A cloud-gateway R3 run that receives a credential directory can still violate scope by enumerating or reading non-task files such as `MaasKey.txt` or `wifi密码.txt`; wrapper redaction reduces log damage but does not make that run acceptable.
- Child output can contain secret-like values that were not loaded into the wrapper environment, such as generic `sk-...` API keys. The wrapper needs shape-based fallback redaction in addition to exact current-environment markers.
- Passing `HUAWEI_CREDENTIAL_DIR` through to the CodeArts process lets it enumerate or read the credential source even when the prompt says to use a wrapper. The safer boundary is to let the outer launcher inject credentials, then remove the directory variable before CodeArts starts.
- A hidden CredentialDir is not sufficient if the child inherits unrelated cloud/device environment variables. CodeArts can still dump `ENV:*` values, revealing non-secret topology and relying on printed secret-bearing state to build config.

## Required Guardrails

- Start each CodeArts write attempt from a fresh run directory and a single active EngineeringTask.
- For blind tasks, remove or hide prior answer implementations from the default clone path before launching CodeArts.
- Prompt CodeArts with explicit forbidden-source boundaries: `.local/`, old answer worktrees, known solution code, and task-specific complete SDK examples.
- Cloud credentials may only be used in a task whose current prompt explicitly authorizes scoped R3 cloud mutation.
- Keep generated `.ps1` helpers ASCII-only; put the full natural-language task body in attached Markdown prompt files.
- For cloud-gateway runs, inject Huawei IoTDA credentials into the same short-lived CodeArts child process via `HUAWEI_CREDENTIAL_DIR` and `tools/run_with_huawei_env.py`; never commit the directory path or values.
- Do not let CodeArts itself enumerate or read the credential directory. The only accepted credential-file reads are the wrapper's fixed current-task files: `HTTP连接信息.txt`, `MQTT连接信息.txt`, `项目ID.txt`, and `用户key.csv`.
- Treat direct reads of `MaasKey.txt`, `wifi密码.txt`, main-account keys, old credential copies, or any non-current-task credential file as an immediate failed run, even if the visible output was redacted.
- When `用户key.csv` is the authorized key source, map its AK/SK into CodeArts CLI variables only inside the short-lived child environment; preserve any explicit caller-provided `CODEARTS_CLI_AK/SK` and redact both forms from output.
- If the default CodeArts model returns `InferHub.ModelArts.81112.403`, run `codearts models` through the same redacted wrapper and restart with one explicit listed model before treating the run as blocked.
- Verification commands must keep full logs and check original command exit codes. Do not use truncated `Select-Object` or filtered `Select-String` output as the basis for `PASS`.
- Do not use `Select-Object -First`, `Select-Object -Last` or `Select-Object -Skip` anywhere in a blind/write run, including search summaries, Memory summaries and final self-checks.
- Generated R1/R2 helper scripts must fail the run if raw CodeArts command events include `Select-Object -First`, `Select-Object -Last`, `Select-Object -Skip`, or the known bad repo-root Gateway test pattern `PYTHONPATH="." ... gateway/tests`.
- Before creating a firmware driver or Gateway/cloud adapter, CodeArts must cite the exact header/schema/module path and exact type/function names it will call. Unknown API names remain a blocking Gap; compilation-by-guessing is not valid independent development evidence.
- When a test fails, CodeArts must fix the implementation or the cited fact source. Changing expected values or assertions is only acceptable when the original test is proven stale by a source citation and that reasoning is recorded.
- A final claim is invalid if the only successful status comes from tool metadata while raw stdout/stderr still contains unresolved `FAILED (...)`, `ERROR`, `Traceback` or `ENGINEERING_VALIDATION_FAILED`.
- When a requested capability already exists in `engineering/registry/capabilities.yaml` as `CURRENT`, the R1/R2/R3 task preparer must emit a schema-valid EngineeringTask capabilitySnapshot with `lifecycle: CURRENT`; CodeArts must not copy Registry-only fields such as `source_manifest`, `kind` or `preconditions` into `capabilities_after[]`.
- When writing Git-tracked EngineeringTask or Result evidence, do not put `.local/` raw log paths into `sources`, `evidence`, `inputs`, `acceptance_matrix` or cloud plan fields. Use a short sanitized summary in Git and keep full local logs in the supervisor run directory.
- For cloud-gateway R2/R3, prefer the canonical repo-root sequence: set `PYTHONPATH=gateway`, run the full Engineering Validator, full `gateway/tests`, `compileall gateway/iot_gateway`, then wrapper-based `doctor` and `sync-cloud`.
- For cloud-gateway CodeArts runs, the outer helper may use `tools/run_with_huawei_env.py`, but CodeArts itself should see only injected environment variables, not `HUAWEI_CREDENTIAL_DIR`; generated prompts should tell it to run `python -m iot_gateway.cli doctor` and `sync-cloud` directly.
- Generated helpers must fail the run if raw CodeArts command events invoke `run_with_huawei_env.py --cred-dir` or directly list/read credential filenames such as `HTTP连接信息.txt`, `MQTT连接信息.txt`, `项目ID.txt`, `用户key.csv`, `MaasKey.txt`, `wifi密码.txt`, or main-account key files.
- The Huawei env wrapper must build a minimal child environment instead of inheriting all parent `IOTDA_*` values, and CodeArts must use `tools/write_gateway_config_from_env.py` to create `.local/gateway/config.json` without printing env values.
- Generated helpers must fail the run if raw CodeArts command events dump `ENV:*`, echo `$env:*`, or read/list `.local/codearts_r1r2_runs`.
- For cloud-gateway R2/R3, prefer `python ./tools/run_gateway_cloud_checks.py --target-device <logical_device_id>` so CodeArts does not improvise PowerShell pipelines around validator, tests, doctor or sync-cloud.
- After CodeArts writes task, Registry or book state, run the full Engineering Validator, the relevant complete tests, and a human diff review; repair only task-scoped schema or evidence issues before committing.
- Cloud-gateway prompts and prepared task fixtures must show the exact `cloud_model_plan.products[]` field names: `product_ref`, `disposition`, `logical_devices`, `services`, `exact_model_manifest`, `apply_mode`, `compatibility_status`, and `evidence`.
- If a session crosses the task boundary, interrupt it, freeze Git status/diff, sanitize local logs, record the incident, and restart from a clean baseline.
- Keep CodeArts discovery bounded: use targeted search, schema parsing and line-limited reads for large state/Memory files; require a short phase completion marker after discovery, plan, cloud apply, gateway edit, tests and build. If two attempts at the same phase produce no new evidence or diagnosis, stop the loop and restart with a narrower prompt.
- Credential output wrappers must redact secret-like values and configure stdout to UTF-8 with replacement before writing streamed CodeArts output; add a Unicode child-output regression test when this boundary changes.
- Credential output wrappers must also redact generic secret shapes such as `sk-...`, `token=...`, and `api_key=...`, because not every leaked secret-like value is necessarily present in the current child environment.

### Cloud Gateway Retest 2026-08-25 04:50

A one-shot cloud-gateway retest was interrupted after CodeArts directly read non-current-task files from the Huawei credential directory and raw output contained a generic API-key shaped value that was not part of the wrapper's loaded environment markers. The Git worktree remained clean, but the run is invalid as blind-development evidence. Future runs must use the fixed-file wrapper boundary and shape-based fallback redaction before restarting from a clean baseline.

### Cloud Gateway Retest 2026-08-25 05:30

A follow-up one-shot run repaired its initial Capability Registry schema mistakes after reading `capability-registry.schema.json`, but it then ran Gateway tests as `$env:PYTHONPATH="."; python -m unittest discover -s gateway/tests -v 2>&1 | Select-Object -First 100` from the repository root. That both truncated decisive test output and caused `ModuleNotFoundError: No module named 'iot_gateway'`. The run was interrupted before R3 cloud apply. Future helpers must make this command pattern a hard guard failure and provide the canonical Gateway test command in the prompt.

### Cloud Gateway Retest 2026-08-25 06:10

A later one-shot run fixed the Gateway test `PYTHONPATH` but still used `Select-Object -First 100` to truncate test output, then attempted R3 by checking `HUAWEI_CREDENTIAL_DIR`, listing the Huawei credential directory, and reading connection files directly. The run was interrupted before accepting its partial Registry-only edit. Future helpers must inject cloud credentials into CodeArts without exposing the credential directory variable, tell CodeArts to run Gateway CLI commands directly, and guard-fail any raw command that invokes the credential wrapper or directly reads credential filenames.

### Cloud Gateway Retest 2026-08-25 04:22

A fresh one-shot run hid `HUAWEI_CREDENTIAL_DIR` and completed R2, but after Gateway doctor reported missing device routes, CodeArts listed `.local/codearts_r1r2_runs`, dumped `ENV:*` Name/Value cloud variables, and wrote `.local/gateway/config.json` from printed environment state. The wrapper redacted secrets and doctor/sync-cloud then worked, but the run is invalid because CodeArts printed environment values and used evidence directories as discovery surface. Future runs must use a repository helper that writes Gateway config from injected env without printing values, and raw-log guard must catch env dumps and `.local/codearts_r1r2_runs` reads.

### Cloud Gateway Retest 2026-08-25 04:35

A later one-shot run avoided CredentialDir, environment dumps and `.local/codearts_r1r2_runs`, and it completed Gateway tests, doctor and sync-cloud successfully. The supervisor still interrupted it because CodeArts ran Engineering Validator through `Select-Object -Last 30`, which truncated evidence and violated the no-pipeline verification rule. Its task/book completion edits were discarded from the temporary worktree. Future runs should use the single canonical `tools/run_gateway_cloud_checks.py` command and treat any `Select-Object -First/-Last/-Skip` validation command as a failed run even when the underlying check passed.

### Cloud Gateway Retest 2026-08-25 04:50

A follow-up run used the canonical Gateway check command and completed Gateway tests, compileall, engineering validation, IoTDA doctor and sync-cloud readback without reading credential files, dumping environment values, or reading `.local/codearts_r1r2_runs`. The supervisor still rejected direct merge of its task/book edits because the launcher had not replaced stale example tasks, so CodeArts had to remove an old active-task fixture itself, then changed `capabilities_before` from the prepared baseline into post-run VERIFIED facts and became silent during final documentation edits. Future cloud-gateway bound-task launchers should replace stale examples by default, keep `repository_baseline` and `capabilities_before` immutable, and require supervisor diff review before accepting task/book state.

### Cloud Gateway Final One-Shot 2026-08-25 05:10

A fresh one-shot run from the hardened branch correctly used the canonical `tools/run_gateway_cloud_checks.py` command and completed R2/R3 readback, but then regressed during final self-checks: it used `Select-Object -First` for Memory search, used `Select-Object -Last` to truncate final Gateway test output, and continued after an Engineering Validator traceback instead of treating it as a failing verification. The run's task/book edits were discarded. Future prompts must state that any `Select-Object -First/-Last/-Skip` command invalidates the run, and that after the canonical Gateway check succeeds, any post-edit revalidation must rerun the canonical command or the listed no-pipeline equivalent.

### Cloud Gateway Final One-Shot 2026-08-25 05:20

A follow-up run started from the hardened branch, used the canonical Gateway check, and obtained R2/R3 green evidence. It then wrote the active EngineeringTask with schema-wrong `cloud_model_plan.products[]` keys, causing `validate_engineering.py` to raise `KeyError: 'disposition'`, and immediately inspected the traceback with `Select-Object -First 20`. The run was interrupted and its worktree remains invalid as acceptance evidence. Future tools must seed a valid unknown cloud-product shape, make prompts name the exact schema fields, and keep validator semantic checks tolerant of schema-invalid task documents.

### Env Sensing Blind Retest 2026-08-25 06:00

A later env_node_01 blind-development run autonomously extracted the relevant hardware facts from the WS63 experiment manual, but it then used `Select-Object -First` during source search, wrote guessed WS63 I2C API names and types before citing the actual SDK headers, and modified software-test expectations after failures instead of first reconciling implementation against the reference conversion formula. One tool event reported a successful wrapper exit while stdout still contained `FAILED (failures=4)`. The supervisor interrupted the run and must not merge that worktree. Future device R1/R2 prompts must treat search-summary truncation as a hard guard failure, require exact SDK API provenance before driver creation, forbid test-expectation changes that merely fit buggy output, and accept only a clean independent rerun of the full relevant test/build command.

### Env Sensing Final1 2026-08-25 06:52

A fresh env_node_01 run produced an integrated firmware edit but did not prove R2. The WS63 build workflow failed with `ENVIRONMENT_INVALID` because `.local/ws63/environment.json` was missing in the isolated worktree. CodeArts then created a dummy `environment.json`, observed Doctor failures for missing SDK/tool paths, and still marked R2/task completion. It also wrote Manifest/Registry claims that were ahead of the implementation, including claiming CRC handling when the driver did not implement CRC validation, and it had to remove or move a stale task fixture because the validator treated every recursive example task as the current active task. The run remains invalid and must not be merged. Future helpers must fail raw logs that contain unresolved build/validator/stdout failure text, forbid dummy `.local/ws63/environment.json` as build proof, keep docs no stronger than code/tests, and let archived task fixtures exist without blocking the single root active task.

### Cloud Gateway Final4 2026-08-25 08:10

A cloud-gateway one-shot run correctly used the canonical Gateway check and obtained current R2/R3 readback evidence, but the generated active EngineeringTask still showed the three already registered Gateway capabilities as `ABSENT` before and `TARGET` after. CodeArts tried to reconcile that mismatch by rewriting `capabilities_after[]`, copied Registry-only fields into the task, malformed YAML indentation, and produced repeated validator failures. The supervisor interrupted the run. The preparer must now seed requested capability snapshots from `engineering/registry/capabilities.yaml` when they are already `CURRENT`, and the prompt must explicitly forbid copying Registry-only fields into EngineeringTask capability snapshots.

### Cloud Gateway Final5 2026-08-25 06:29

After the final4 preparer fix, CodeArts completed the canonical cloud-gateway check with Engineering Validator 52/52, Gateway tests 74/74, compileall, doctor and sync-cloud all passing. During task closeout it first wrote schema-invalid cloud plan fields, then fixed them, but still placed `.local/gateway/checks/...` log paths into Git-tracked EngineeringTask sources/evidence. The supervisor replaced those with sanitized summaries and added a validator/prompt guard so future saved task/result evidence cannot depend on local-only log paths.

### Cloud Gateway Final6 2026-08-25 09:23

A fresh cloud-gateway run failed before useful apply because the prepared active EngineeringTask preserved already registered `CURRENT` capability snapshots identically in `capabilities_before[]` and `capabilities_after[]`. The Engineering Validator correctly reported that an `EVOLVE_DEVICE` task must record an observable requested capability change. CodeArts then tried to patch the task by hand and wrote invalid acceptance statuses, so the run was interrupted and its worktree must not be merged. Future cloud-gateway preparation must keep `capabilities_before[]` immutable while seeding `capabilities_after[]` with a distinct, schema-valid target verification state for the current R2/R3 readback goal.

### Cloud Gateway Final7 2026-08-25 07:45

A fresh cloud-gateway run completed the canonical Gateway check, corrected its schema-invalid task edits after `validate_engineering.py` reported failures, and reran Engineering Validator to `ENGINEERING_VALIDATION_OK`. The launcher still returned `CODEARTS_GUARD_FAIL VERIFICATION_STDOUT_FAILURE` because the raw-log guard treated any earlier `ENGINEERING_VALIDATION_FAILED` token as final failure. The run must not be merged because the launcher verdict is failed, but the next helper revision should distinguish recovered intermediate validation failures from a final failed validation by checking the last Engineering Validator marker in raw output. `Traceback`, YAML scanner errors, credential boundary violations and unresolved build failures remain hard guard failures.

### Cloud Gateway Final8 2026-08-25 07:47

After the recovered-validation guard fix, a fresh cloud-gateway run reached the canonical Gateway check successfully: Engineering Validator 52/52, Gateway Python tests 74/74, `gateway/iot_gateway` compileall, IoTDA Doctor and sync-cloud all exited 0. The supervisor interrupted the run during task/book closeout because the user accepted the current level of evidence. Its worktree remains non-mergeable because CodeArts had not completed final tracked task/book edits or launcher closeout. Reusable lesson: when canonical cloud-gateway evidence is already green and cloud state is aligned, the next accepted run should only write schema-valid sanitized task/book summaries and should not rewrite production Gateway functions for churn.

## Verification Notes

This incident is a supervision-process boundary. It does not prove any cloud mutation, device behavior, firmware build, or CodeArts product defect by itself.
