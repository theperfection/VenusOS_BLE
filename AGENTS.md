# VenusOS BLE repository instructions

## Security and publication

- Handle AES keys, SSH credentials, passwords, tokens and PINs only in the authorized local session. Keep them out of the repository, process arguments, Codex Cloud and GitHub Secrets.
- Exclude addresses, serial numbers, hostnames, personal paths, operating configurations, logs, radio captures, private reports and archives from the publication checkout. Inspect filenames, messages, author and committer metadata, annotated tags, ignored files and untracked files as well. Remove local material from the checkout before auditing it.
- Use only synthetic, reproducible fixtures or public sources with verified licensing and attribution. Exclude secrets from encoded data. Keep local values out of rules, tests and CI.
- Run the public audit with Gitleaks in a complete clone and name the exact refs. The local session also runs the private audit and its hooks. An unavailable, incomplete or failed check blocks publication. Investigate every finding. Rewriting history to bypass a block is prohibited.

## Development and contribution

- Preserve the MIT license, authors and upstream references. Separate fixes, tests and security changes into coherent commits.
- Keep hardware access read-only and changes within the request. Verify D-Bus types, measurement validity and single accounting when changing the mapping.
- Run automated tests in Cloud or an isolated local environment. Reserve SSH, installation, credentials, BLE radio and GUI/VRM checks for the authorized local session. Record the commit that passed each kind of verification.
- Propose PRs with reproduction, tests and outstanding hardware checks. Obtain authorization before publishing or modifying an operational installation.
