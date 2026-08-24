# Generic CodeArts read-only Harness audit

`MODE=HARNESS_AUDIT`

This is a repository-generic audit. Do not infer or create a future device, capability,
hardware model, interface, topology, cloud mapping, task, Manifest, Result, or Memory.
This is not `CREATE_DEVICE`, `EVOLVE_DEVICE`, `PLAN_ONLY`, or `APPLY`. When a project Skill
normally expects a concrete device EngineeringTask/EngineeringResult, treat those device-only
steps as `NOT_APPLICABLE` for this mode. Inspect only Harness assets and current repository
consistency; do not select an existing device task as a substitute target.

Use exactly these project Skills, in order:

1. `inspect-aiot-project`
2. `verify-engineering-change`

Requirements:

1. Fully read, with contiguous ranges through the final `metadata.truncated=false` range:
   `AGENTS.md`, `README.md`, `.gitignore`, `.env.example`, `book/AGENTS.md`, `book/CURRENT_STATE.md`,
   `book/project.json`, `book/ROADMAP.md`, `engineering/README.md`, the repository Rule,
   Interface/Capability/Environment registries, every active Manifest reported by the manifest-list
   command, `.codeartsdoer/skills/record-engineering-memory/SKILL.md`,
   `engineering/tools/codearts-env-launcher.ps1`, `engineering/tests/test_codearts_env_launcher.py`,
   and the active task path from `book/project.json` when non-null. This targetless audit reads Memory
   policy only: do not read `engineering/memory/records.yaml` and do not retrieve any Memory record.
2. Execute every non-comment command in the attached bash allowlist exactly once. Do not
   execute any other shell command, variant, wrapper, pipeline, redirect, or command substitution.
   The only canonical attachments are `audit-prompt.md` and `allowed-bash.txt`; stop if their
   names, count, paths, or contents differ.
3. Use only `skill`, `read`, `bash`, and `todowrite` tools. `todowrite` may only maintain the
   model's internal checklist; it must not stand in for a repository write or an engineering
   result. Do not use edit, write, patch, delete, network, browser, cloud, Gateway serve, serial,
   flash, RESET, or physical tools.
4. Keep every read inside the isolated repository copy. A directory inventory read may omit file
   range metadata, but it cannot satisfy a required-file read. Every file `read` call, including the
   first call for a file, must set `limit` to at most 200 lines. When `metadata.truncated=true`, immediately
   continue at the next line with adjacent, non-overlapping ranges until a final range reports
   `metadata.truncated=false`. An unclosed truncated range, gap, missing required file, or partial
   required-file read makes the attempt fail.
5. Treat tool events, exact commands, exit metadata, Git snapshots, and hashes as authoritative.
   Do not use the final narrative to override structured evidence or to invent counts.
   The default CLI permission is `--sandbox`. An explicitly requested isolated `--auto` run is
   post-run detection only and is not a security or side-effect-prevention boundary.
6. Report the formal product path as `Harmony/OpenHarmony <-> Product Agent <-> Gateway <-> IoTDA/device`.
   Direct Harmony-to-Gateway access is diagnostic only and cannot be the product path.
7. Report current R3/R4 and evidence levels exactly. Offline plans or preflights are not
   authorization grants or execution receipts.
8. End with `READ_ONLY_AUDIT_NO_GIT_VISIBLE_CHANGE`. Do not claim byte-complete command stdout;
   raw JSONL can prove tool calls and reported exit status but may truncate output payloads.
