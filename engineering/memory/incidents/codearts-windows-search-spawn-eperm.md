# CodeArts Windows search process spawn failure

## Observation

Across multiple independent CodeArts sessions, 18 glob/grep attempts failed while starting the
bundled `rg` search executable and reported `uv_spawn EPERM`. The failure occurred before a valid
repository search result existed.

## Current cause status

The bounded cause is that the internal search child process could not start. Available evidence
does not distinguish Windows ACL, packaged executable location, sandbox policy, or another host
restriction, so the deeper root cause remains unverified.

## Safe fallback

- Mark the search operation as failed and the requested presence/absence fact as `UNKNOWN`.
- Use exact `read` when the path is known.
- Otherwise use deterministic Windows `Get-ChildItem` and `Select-String -SimpleMatch`, or an
  explicitly escaped regex, through an explicit command allowlist with terminating error semantics.
- A PowerShell fallback that printed an invalid-pattern or other non-terminating error is failed even
  if the shell process exits 0; it must not be followed by a synthetic “no matches” conclusion.
- Do not classify a target as `CREATE_DEVICE`, report a missing interface, or fill a Gap from an
  empty result produced by a failed search process.

## Opaque external evidence identifiers

The 18 observed matches are distributed across seven ignored raw JSONL artifacts. Their SHA-256
values, in chronological evidence order, are:

- `ea5cfc3a365596a1d1f02129b216e3a0803d6d135ebb69a2a70932706db421cb`;
- `df4984562ac48f4a44071b5423c297059ae4d98f063a676759d7db716ef9577c`;
- `11307d892b2e6200a6aa49ca46db4543273b7c6fccbff768ea054bd28e3b5e92`;
- `75f1a5d3b305796870131d74801b7b9bbe7df0af86c0ea0c7e4c696b98ed107f`;
- `cc11dbc37ca80e963fdd7e6af604a08ab1d2107d9dcd73adf56c7e67e29167c4`;
- `d788e34dec8bda88dda92d9e273fc87a4464dcbe1057c34431a7b6371d2e44e2`;
- `342e35a2dfaab7ae7cbaa1e2d5fcb1ef3f3222f7e3347836aaa93cc147db2b97`.

## Promotion requirement

Keep this lesson quarantined until a repository test can reproduce the failure cause or a newer
CodeArts version is independently shown to recover through a deterministic fallback.
