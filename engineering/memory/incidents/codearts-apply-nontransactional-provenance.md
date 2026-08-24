# CodeArts APPLY observations require rollback caution and actor provenance

## Observations

- One APPLY session reported three stale-edit failures equivalent to “file modified since last
  read” while the shared working tree also changed outside the current tool call.
- An interrupted APPLY session had no normal final stop event but left tracked modifications and
  non-ignored untracked files in the working tree.
- The initial CodeArts R1/R2 output was incomplete. Later supervisor corrections and replacement
  implementation produced the stable E1 result, which was then audited independently. Collapsing
  these stages into one “CodeArts completed it” claim would misattribute the final bytes.

## Single-writer candidate rule

Unless the current engine has separately verified transactional rollback evidence, APPLY should run
against a frozen, single-writer isolated copy. When a stale-read conflict or an
external dirty change appears, stop editing, capture expanded status, binary diff and the complete
Git-visible tree, then re-read and establish a new baseline. The identity of the external writer in
the observed session was not independently proven, so this concurrency rule remains a candidate.

## Interrupted-run candidate rule

No repository transaction or automatic rollback guarantee was established for the observed APPLY
engine. After interruption, capture
the partial patch and untracked inventory before any retry. Do not assume the tree is clean and do
not blindly resume the same optimistic edit sequence. This remains a candidate until a repository
failure-injection test verifies the recovery workflow.

## Attribution rule

Every actor stage must have its own before/after status, binary patch, untracked inventory or tree
hash, and session/run identifier. Report CodeArts output, supervisor corrections, and final audit
separately. A final claim may attribute only bytes whose producing actor and stable verification
stage are both preserved.

## Opaque external evidence identifiers

- APPLY raw JSONL: `cc11dbc37ca80e963fdd7e6af604a08ab1d2107d9dcd73adf56c7e67e29167c4`;
- interrupted expanded status: `5cf70385e6a7536ed0c2682ef1c01430a9b8ad4836cc49c3fd829813ae2f3ca4`;
- interrupted diff-stat: `abc1f39e42cc89c2360446edd00f4fde37e91b8b8bc4ceda160eeaae87e183d6`.

## Verification

The repository read-only runner already provides isolated source/copy snapshots, per-attempt
directories, unique nonce/session binding, and final Git integrity checks. These controls verify the
evidence shape used by the attribution rule, but they do not yet implement APPLY_R1_R2.
