# CodeArts runner evidence integrity

## Scope

This incident summarizes reusable Windows and CodeArts CLI 26.8.8 behavior. It contains no
credentials, local absolute paths, raw transcript, command output, or task-specific device fact.

## Observations

- Prompt-only restrictions did not reliably constrain tool selection. Fresh sessions sometimes
  invoked Skills, reads, or shell commands outside the natural-language request.
- Across reviewed sessions, 38 `read` tool events reported `status=completed` together with
  `metadata.truncated=true`; the final isolated audit contained three such events. Completed means
  the tool returned, not that the requested file was read completely.
- The final model narrative twice said 15 commands while structured tool events, the exact
  allowlist, and the independent checker all showed 14.
- A previous write attempt lost the authenticated process before session export. The later
  isolated audit exported successfully by performing `run` and `export` in the same short-lived
  worker before clearing the authentication environment.
- On Windows, the CodeArts tool named `bash` used PowerShell command semantics. Literal `\n`
  sequences and untested POSIX multi-path forms did not behave as intended.
- CodeArts CLI 26.8.8 `run --help` exposed `--sandbox` and `--auto`, but no per-run exact
  Skill/tool/command allowlist flag. Exact allowlist checking therefore occurs after tool execution.
- A live sandbox audit automatically used `todowrite` for its internal checklist. That tool did not
  change a repository file, but the first checker classified every tool name containing `write` as
  a file mutation and rejected the run. Tool names require exact semantic classification; substring
  matching is not an evidence boundary.
- Deep Launcher evidence paths made `git show <commit>:<source>` fail with `Filename too long` inside
  the Windows isolation copy even though `git cat-file` could resolve the commit and the same
  Validator passed in the shorter source checkout. Evidence path length is therefore part of the
  executable audit environment, not cosmetic naming.
- CodeArts may use `read` on a directory to inventory a contained path. Directory-list events do not
  carry file line-range metadata and must not be mistaken for incomplete file reads or accepted as
  coverage of any required file.
- A later review of the legacy final audit found three required reads whose final tool state was
  simultaneously `status=completed` and `metadata.truncated=true`. Its old checker PASS was therefore
  reclassified as `CURRENT_POLICY_INCOMPLETE`; command and Git-integrity observations remain usable
  only for their own dimensions.
- The first credential-Launcher attempt preserved a FAIL receipt after concurrent repository drift
  and an over-broad `todowrite` mutation classification. The second preserved a FAIL receipt after a
  deep Windows evidence path and directory-read range classification caused false failures. The
  successful retry used a single repository writer, a short evidence/workspace path, exact mutation
  tool semantics and distinct directory/file read policies. Failed attempts remain evidence for the
  guardrails; they are not rewritten as successful invocations.

## Cause and reusable rule

The prompt, CLI process, session export, each tool shell, tool metadata, and final model narrative
are independent boundaries. A trustworthy verdict therefore needs an acceptance gate outside the
model: an exact task nonce, canonical attachment identity, Skill/tool/command/read checks, all
terminal statuses, session binding, Git before/after integrity, and credential-value scanning. This
post-run gate is detective; it does not prevent a side effect that already occurred. Generic audits
must default to sandbox, while isolated auto remains an explicit R2 exception and not an OS safety
boundary. Raw JSONL can prove tool calls and reported exit metadata but may not contain byte-complete
command stdout. `todowrite` may be explicitly allowed only as session-local checklist state; actual
file mutation tools remain forbidden, and unchanged source/copy Git evidence is still mandatory.
Keep the generated evidence/workspace path bounded on Windows. Classify a contained directory read
separately while retaining the 200-line/range/continuation policy for every file read.

## Verification

The repository runner now verifies exact session input, CLI version, workspace, ordered Skills,
canonical attachments, the exact command multiset, failed reads and incomplete truncated-read continuations,
final sentinel, worker exits, session export,
credential marker, and source/copy Git integrity. Its deterministic checker unit suite constructs evidence
fixtures for optional session-local `todowrite`, contained directory inventory, extra tools, extra commands, outside reads, wrong Skills, failed reads, truncated reads,
prompt/session/attachment mismatch, tree drift, and credential failure; every negative case is rejected and
the valid fixture returns `CODEARTS_AUDIT_EVIDENCE_UNIT_TEST_PASS`. These fixtures exercise the checker only
and are not recorded as CodeArts invocations.

### Live PASS: codearts/20260824-143857-2d4f13c18ab3

A real Launcher-backed sandbox audit on CLI 26.8.8 and model `GLM-5.2` completed with 72 JSONL
events, both required Skills in order, 6/6 allowed Bash commands, 30 reads, 18/18 required-file
coverage, no mutation tools, a valid session export, the expected final sentinel, and 11/11 source/copy
Git-integrity pairs. Twelve individual read events were truncated, but their continuation ranges closed
the required files; `incomplete_truncated` was empty. The exact Bash command multiset passed while the
observed execution order differed from the allowlist, so this evidence does not claim command-order
identity. `todowrite` appeared only as the allowed session-local checklist tool. This establishes one
live E1 read-only audit, not APPLY, cloud or device evidence.

Opaque hashes for that sanitized evidence are:

- launcher receipt: `eafed81c4677dae5932f4317c73e267eee607d0ab77c22b7238ba41e73b52243`;
- runner summary: `422eba713df52057985e110bd0477d215d10a324d6afcff07270eeba86dd4c7a`;
- harness verdict: `682459ca034dfd7216895ff33b888c65f800e242d9c9f86db52ad2167d2988e0`;
- credential scan: `2c5e64320c22d7cf228a0afe47552a31b442720733cdb58062139dcc3ab3f696`;
- integrity map: `921b5cac5019540b269f27dbe7affde49f6f0de999a719b2d0d985bd74ae636d`.

## Opaque external evidence identifiers

The ignored raw artifacts are not repository Memory sources. Their SHA-256 values are retained only
as opaque correlation identifiers so a maintainer who still has the local evidence can verify which
bytes the sanitized incident summarized:

- legacy final-audit raw JSONL: `b23f3bfe5a2468b9e0a0d11845d4a48eb01ffb454ddfedeb8ff43087692f3d39`;
- legacy final-audit session export: `e3288d33dae45bc2564751e52dd0c4ec95f8b2ab94a9b1e4601f120395ccedce`;
- prompt-scope observation raw JSONL: `d10a2b3bb2667fb5c37284ef8194c58955d9984f0de72efcc4d9e779d4cb98c1`.

## Limits

This evidence applies to the observed CLI version and Windows execution shape. It does not prove
future CLI versions, byte-complete stdout, pre-execution containment, APPLY safety, cloud access, or
physical-device behavior.
