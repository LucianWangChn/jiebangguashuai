# CodeArts 26.8.8 project Skill status line-ending incident

Incident ID: `codearts-skill-status-line-endings-20260823`

## Scope

- Product: CodeArts CLI 26.8.8
- Environment: Windows
- Component: project Skill status persistence
- Generated state file: `.codeartsdoer/skills/ProjectSkillStatus.txt`
- This incident contains no device facts, credentials, local absolute paths, raw logs, or future-task assumptions.

## Symptom

A multi-entry project Skill status file was prepared with every entry enabled. On the first CodeArts bootstrap, only the first Skill was reported disabled. Its `SKILL.md` frontmatter had already parsed successfully, and there was no duplicate-name or invalid-header error.

## Reproduction and diagnosis

1. The pre-bootstrap status payload used LF-only line endings.
2. The CodeArts 26.8.8 implementation inspected during diagnosis splits project Skill status records only on CRLF and persists rewritten records with CRLF.
3. With LF-only input, the document is treated as one logical record. The first key consumes the remaining lines as part of its value, so that value is not exactly `true`; later keys have no parsed override and fall back to their default enabled state.
4. The subsequent CodeArts rewrite changed the generated file to CRLF and persisted the first entry as disabled, which explains why later restarts reproduced the same state.

Sanitized external evidence identifiers retained for audit correlation:

- pre-bootstrap-edit session SHA-256: `05d548b7b32b37f55615150c3aea3fc1baef1a43f9223906c9c7aa93b88a9abf`
- first-bootstrap kernel log SHA-256: `582cee99e4e9166a4bf290918d78d720491f4187d24aadf81a98c54ddc044ab5`
- post-bootstrap generated-state snapshot SHA-256: `0332fc2ffc843ef5dbb05159bd84ec90d4bc1e355b3b1633e43fec8078441b54`

The raw sources remain outside the repository. These hashes identify the diagnosed evidence set without copying its contents.

## Recovery and verification

1. Prefer the CodeArts Skill management interface to enable the affected project Skill so the product owns the persistence format.
2. If that interface is unavailable, make only a precise status-file repair that preserves the known entries and writes CRLF. Record before/after hashes; do not use a generic patch operation on this generated state file.
3. Restart CodeArts and require all of the following before declaring recovery:
   - the intended entries remain enabled in the generated state file;
   - the bootstrap log no longer marks the Skill disabled;
   - the CodeArts Skill listing includes the Skill as enabled.

The recovery was performed on 2026-08-23 by removing the stale generated state and
letting CodeArts bootstrap it again. The post-restart checks passed for all six project
Skills: the regenerated file contains six `true` entries, the bootstrap no longer
reported a disabled project Skill, and the debug Skill listing contained all six project
Skills including `create-device`.

Sanitized recovery evidence identifiers retained for audit correlation:

- pre-recovery generated-state SHA-256: `0332fc2ffc843ef5dbb05159bd84ec90d4bc1e355b3b1633e43fec8078441b54`
- post-recovery generated-state SHA-256: `c66722d9d437bc22e23c91e039daa2c5b4646f15ddbf158c1df05101327cb8cc`
- post-restart debug Skill listing SHA-256: `c61268bd972495fd43d752010bc1323c6c20099e4edb6ef24318332c9a374247`

The raw recovery sources remain outside the repository. These identifiers establish
that the original recovery gate has passed, but they do not by themselves provide a
repository-contained E1 regression test for future CodeArts versions.

## Lifecycle decision

Keep the associated Engineering Memory in `CANDIDATE` quarantine even though this
recovery passed, because the durable repository evidence is still an incident report
rather than a repeatable E1 regression check. Promote it only after a repository-bound
E1+ check independently proves the parser behavior and recovery. A later CodeArts
version must be re-inspected before applying this diagnosis, because the parser or
persistence format may have changed.
