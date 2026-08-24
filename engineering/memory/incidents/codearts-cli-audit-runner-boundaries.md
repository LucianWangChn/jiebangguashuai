# CodeArts CLI audit runner boundaries

## Scope

This incident concerns headless CodeArts CLI 26.8.8 audits on Windows when an engineering verification needs local build tools, Python imports, localhost HTTP/SSE servers or thread synchronization. It is runner behavior, not a device, cloud or capability fact.

## Reproduction matrix

| Runner form | Unchanged worktree result | Observation |
| --- | --- | --- |
| `codearts run --sandbox` | Validator and Doctor passed; Gateway loopback/API tests reported 16 failures while non-network tests remained available | The sandboxed runner changed the conditions under which localhost server and client tests executed. |
| Normal PowerShell immediately after the sandbox run | Gateway pytest reported 94 passed and 4 subtests passed | The same copied Git-visible files passed outside the CodeArts command sandbox. |
| CodeArts tool call without command-local `PYTHONPATH` | Gateway pytest stopped during collection with 13 import errors | Environment assignment in a different tool call was not inherited. |
| CodeArts isolated copy with `--auto` and `$env:PYTHONPATH = ".\\gateway"; python ...` in one call | Gateway unittest passed and pytest reported 94 passed and 4 subtests passed; Agent, Harmony and WS63 R2 checks also passed | Allowing loopback only inside a disposable copy restored a comparable R2 environment. |
| `-f <file> <prompt>` without ending the array option | The prompt was interpreted as another file path | The audit session did not receive the concrete task even though the CLI process returned. |

The original repository and both isolated copies were compared with Git status, binary diff and SHA-256 manifests before and after the runs. No Git-visible source file changed during the successful audit.

## Root cause

The CodeArts conversation, each tool shell, the CLI permission mode and command-line parser are separate boundaries:

- shell environment changes are local to one tool invocation;
- `--sandbox` changes localhost and process behavior relevant to integration tests;
- `--auto` removes that runner restriction but therefore needs filesystem containment and post-run tool/hash checks;
- the array-valued `-f/--file` option can consume a following positional prompt.

Treating those boundaries as transparent produces false repository failures or a session that silently audits the wrong input.

## Recovery and verified invocation

1. Capture branch, HEAD, status, binary diff and a SHA-256 manifest of all tracked and non-ignored untracked files.
2. Copy the current dirty worktree, including `.git`, into ignored disposable evidence storage; exclude the original `.local`.
3. Put the concrete flattened prompt immediately after `codearts run`.
4. Use `--auto` only for the disposable copy when localhost R2 tests are required. The prompt must deny edits, Web/cloud/hardware access, commit/push/reset/checkout and R3/R4 actions.
5. Keep every environment assignment in the same shell command as its dependent test.
6. Do not truncate test output. A first command-shape failure must be reported separately from the corrected rerun.
7. Parse raw JSONL to require the intended Skills, reject edit/write/delete/apply-patch tools, inspect every executed command, and fail any required `read` whose terminal metadata is truncated.
8. Export the session and compare exact input, canonical attachments, original/copy status, diff and SHA-256 manifests before accepting the audit.

The legacy final audit used `inspect-aiot-project` and `verify-engineering-change`, ran the full R2 software matrix, and its old checker returned PASS. A later current-policy review found three required reads with `metadata.truncated=true`, so the overall receipt is now `LEGACY_CHECKER_PASS / CURRENT_POLICY_INCOMPLETE`. The independent local software/build evidence still keeps the project at `PARTIAL / E1`; the incomplete CodeArts receipt is no longer a condition of that E1 result.

## Boundaries

- This lesson is specific to the observed Windows and CodeArts CLI 26.8.8 runner behavior; revalidate after a CLI or sandbox implementation change.
- `--auto` is never permission to run against the original dirty worktree or to access cloud, serial, hardware or secrets. Isolation plus post-run checks are detective controls, not an OS-level pre-execution safety boundary.
- Raw transcripts, credentials and absolute local paths remain in ignored evidence storage and are not Engineering Memory evidence.
