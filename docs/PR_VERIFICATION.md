# Enforce ARES verification before merge

Every pull request in this public repository runs **Verify ARES**. The workflow's
**ARES PR gate** passes only when the backend/frontend tests, PostgreSQL
isolation and recovery checks, live licensed full-text check, container check,
and Compose/browser workflow all pass. Failed, cancelled, or skipped core
jobs fail the gate. GitHub-hosted standard runners are free for public
repositories. The workflow does not use paid APIs, secrets, or external review
services. The separate scientific evaluations may also run on relevant
changes and should still be reviewed.

After the first successful gate run, a repository admin must explicitly
require the **ARES PR gate** status check on **main** in GitHub branch
protection or a repository ruleset. Select GitHub Actions as its source if
available. Keep existing required checks and rules. Neither this workflow nor
an optional AI reviewer automatically makes a check mandatory. These jobs are
configured for a public repository; reassess both billing and merge settings
before changing visibility.

Optional: a maintainer may add CodeRabbit OSS for the public repository only.
Keep AI review advisory, grant access only to this repository, and do not
enable paid add-ons or trials. Use the deterministic CI gate to enforce tests.
