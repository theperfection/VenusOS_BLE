# Contributing

This community fork tracks operational reliability and optional HCI reception. Describe the observed problem, the affected revision and the smallest reproducible case. Keep refactors and release preparation separate from behavioral changes. Contributions retain MIT licensing and upstream attribution. [Project status](docs/PROJECT_STATUS.md) · [Repository instructions](AGENTS.md)

## Privacy and testing

Use synthetic fixtures and public, reusable sources. Keep operating configurations, keys, identifiers, local paths and raw radio captures out of commits, issue bodies, pull requests, tags and workflow logs. Report suspected vulnerabilities privately. [Security policy](SECURITY.md)

Run the functional checks for the applicable revision and record the exact SHA. Separate isolated Python and D-Bus results from hardware evidence. Include which receiver and scan source were used, and mark untested cases explicitly. The [functional workflow](.github/workflows/functional-ci.yml) documents the Linux runner dependencies and commands.

Before publishing files or references, run the publication audit with Gitleaks in a full clone. Name the proposed ref precisely, include the worktree and review commit and tag metadata. The authorized local operator also runs the private audit before a release or stable promotion. Review descriptive GitHub content separately. [Publication workflow](.github/workflows/publication-audit.yml)

## Branches and upstream review

`main` is the integration reference. The reliability PR compares `fix/reliability` with `main`. The HCI PR compares `feature/hci-backend` with `fix/reliability` until reliability is integrated. Cross-cutting housekeeping lives on `maintenance/repository-organization`. The stable branch is reserved for separately authorized promotion after hardware validation.

Keep upstream submissions focused on independently reproducible changes. Compare each change against Dewieinns and MK4001, preserve the original attribution and disclose hardware gaps. Upstream submission and merging require separate authorization. [Release policy](docs/RELEASE_POLICY.md)
