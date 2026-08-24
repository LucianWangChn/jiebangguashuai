# CodeArts credentials need an explicit child-process launcher

## Failure pattern

Passing CodeArts credentials through a long-lived interactive shell or an inline command makes the
credential lifetime and propagation set difficult to audit. Windows child processes inherit the
parent environment by default, so unrelated cloud, device or proxy credentials can also reach the
Doctor or CodeArts process even when the runner itself only names `CODEARTS_CLI_AK` and
`CODEARTS_CLI_SK`. A child process can clear its own environment, but it cannot erase values that
remain in the shell which launched it.

Historical terminal output, chat/session exports and command transcripts are duplication channels,
not credential providers. They may be stale, revoked, copied into backups or retained beyond the
intended run. An engineering Agent must never search those artifacts to recover a credential for a
new invocation. Agent session and trajectory views may persist the same complete command line more
than once, so putting a credential on a command line must be treated as credential disclosure, not
as ephemeral process setup.

## Repository control

`engineering/tools/codearts-env-launcher.ps1` is the credential-bearing public entry for a headless
read-only audit. It applies these controls before starting the strict Doctor or runner:

1. The configured secret path must stay inside the repository, traverse no reparse point, be ignored
   and untracked by Git, and have a current-Windows-user-only non-inherited ACL.
2. The file is strict UTF-8 without BOM and contains exactly the three unquoted, non-empty
   `CODEARTS_CLI_*` records. Unknown, duplicate, padded or malformed records fail closed.
3. The child environment is constructed from an explicit runtime allowlist instead of cloning the
   parent environment. Only the three CodeArts variables are injected; unrelated service
   credentials are excluded. Proxy variables are accepted only in a bounded credential-free form.
4. The strict Doctor must pass before the runner starts. Doctor success proves local prerequisites
   and credential shape only; successful authentication still requires a live runner receipt.
5. Launcher, Doctor and runner output is redacted before it is written to a unique ignored evidence
   directory. The receipt records names and exit codes, never environment values.
6. The launcher clears its own process copies and the controlled child environment in `finally`.
   The invoking shell must clear any bootstrap values separately.

## Verification

The deterministic launcher suite verifies strict parsing, Git-ignore and ACL gates, overwrite
refusal, invalid-secret fail-closed behavior, receipt creation, explicit environment projection and
the exclusion of unrelated secret sentinels. These tests use fixture values and never invoke
CodeArts. A passing suite is E1 evidence for the launcher boundary, not proof of a valid account,
network reachability, model availability or a successful CodeArts session.

### Live PASS: codearts/20260824-143857-2d4f13c18ab3

On 2026-08-24, one real CLI 26.8.8 sandbox audit used the Launcher with a local ignored secret file.
The Launcher, strict Doctor, Runner and post-run checker all passed. Doctor and Runner exited 0
without timeout, the child environment reported `EXPLICIT_ALLOWLIST_V1` with no whole-parent
inheritance, no values were recorded, the credential-value scan passed, and
`credentials_cleared=true`. The bound session was `ses_fcd815e86ffer5RHzFOGXwrq11` using
`GLM-5.2`. The sanitized launcher receipt SHA-256 is
`eafed81c4677dae5932f4317c73e267eee607d0ab77c22b7238ba41e73b52243`.

This time-bound receipt proves authentication and propagation for that invocation. It does not make
the ignored file portable, reveal or preserve either credential value, or guarantee that the account,
network, model or service will remain available for a later invocation.

## Limits

- A current-user-only ACL is access control, not encryption or a secret manager.
- Reparse-point and ACL checks narrow the accepted path, but path validation and file opening are
  not an operating-system-atomic defense against a malicious same-user concurrent replacement.
  Use the Launcher only from a trusted local checkout without an untrusted concurrent writer.
- An environment allowlist prevents accidental variable inheritance; it does not prevent child
  filesystem, network, serial-port or subprocess access.
- The ignored secret file and all raw receipts are local-only state and do not migrate with a clone.
- The live PASS is an observation of one invocation, not a reusable authentication assertion.
- If a real credential appeared in a transcript, preserving this incident does not make that value
  safe. Rotation and deletion of uncontrolled copies remain external account operations.
