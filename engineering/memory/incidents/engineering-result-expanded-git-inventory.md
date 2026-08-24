# EngineeringResult changed-file inventory must use expanded Git state

## Failure pattern

A hand-maintained `files_changed` list can omit new files. Default short Git status may collapse an
untracked directory into one row, while `git diff` omits untracked files entirely. Counts derived
from either source alone therefore disagree with the actual Git-visible file set.

## Resolution

Build the inventory from all three deterministic sources:

1. `git status --porcelain=v1 -uall` for expanded changed paths;
2. `git ls-files --cached` for tracked files;
3. `git ls-files --others --exclude-standard` for non-ignored untracked files.

Hash the tracked/untracked union and compare the task-scoped actual set with EngineeringResult
`files_changed` as a set, not as a narrative count. Historical closeouts reached exact 86/86 and
138/138 coverage only after applying this expanded inventory rule.

## Verification

`Harness.Common.ps1` implements expanded status and the tracked plus non-ignored untracked union.
The deterministic snapshot unit case creates two files under one untracked directory and verifies that
the snapshot reports both paths separately and includes all three Git-visible files. The checker unit
suite ends with `CODEARTS_AUDIT_EVIDENCE_UNIT_TEST_PASS`; it is not CodeArts invocation evidence. The Validator additionally
compares the active Result with `git status --porcelain=v1 -z -uall` when its VERIFIED clean baseline
commit is still the current HEAD; this catches an omitted or stale path before completion claims.

## Opaque external evidence identifiers

- historical 86/86 coverage receipt: `9f04d27b75e0044ddf3bf42e38fc966216bb3a5da880a178a52449dcbcfa97d2`;
- historical 138/138 closeout receipt: `baab15c8c783f950f33cd77def902033988f5eb5ec75b0882065b8b227682472`.

## Limits

This rule identifies repository-visible bytes. Ignored build products and external artifacts need
their own explicit evidence paths and hashes; they must not be inserted into `files_changed` merely
to make counts match.
