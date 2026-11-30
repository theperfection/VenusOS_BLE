# Versioning and release policy

The two VenusOS_BLE upstreams had no Git tags or GitHub Releases at the repository review. The inherited Python package version is `0.1.0`. Use [Semantic Versioning](https://semver.org/) for future releases, with `vMAJOR.MINOR.PATCH` Git tags and matching package metadata when a release is actually prepared. Public compatibility includes configuration, the CLI and D-Bus interfaces. The first release version is selected during release preparation.

## Checkpoints and release channels

Annotated `checkpoint/` tags record audit milestones independently of release versions. The reconciled checkpoint identifies the public starting baseline, the reliability checkpoint identifies the BlueZ candidate, and the HCI hardware checkpoint identifies the exact revision used for the short Cerbo trial. Checkpoint tags identify evidence attached to a revision and confer no release status. Preserve existing tags and use a new tag for each versioned candidate.

| Checkpoint | Public commit | Evidence |
| --- | --- | --- |
| `checkpoint/reconciled-baseline` | `7f35006a06c502802758b76f8d6d31144294c9dd` | Reconciled starting point and baseline Cloud tests. |
| `checkpoint/bluez-reliability` | `bfc3efd66538d8005a88049ae1cb70f799168c77` | Cloud tests and short BlueZ hardware trial. |
| `checkpoint/hci-hardware-trial` | `26e258a3a1d92130a58ebd803c5e6874a59970bc` | Cloud tests and short BlueZ and HCI hardware trials. |

| Channel | Tag example | Publication gate |
| --- | --- | --- |
| Alpha | `vX.Y.Z-alpha.1` | Core automated tests pass and known gaps are documented. Integration remains exploratory. |
| Beta | `vX.Y.Z-beta.1` | Intended scope is complete, primary integration passes and outstanding hardware tests are tracked. |
| Release candidate | `vX.Y.Z-rc.1` | Intended interfaces are frozen, candidate hardware evidence and rollback are complete, and remaining release checks are identified. |
| Stable | `vX.Y.Z` | Required automation, hardware checks, documentation, rollback and audits pass on the exact candidate. Stable promotion and publication receive explicit approval. |
| Hotfix | Next patch version | Target the affected stable line, verify the regression and rollback, then repeat applicable audits and publish a new patch tag after approval. |

Every public tag points to a revision in the public history. Before pushing, audit reachable objects and the tag object in a complete clone, including its message and tagger metadata. Keep release notes free of operational identifiers. Create release candidates when their gates are met. The [draft release notes](FIRST_RELEASE_NOTES.md) document the first fork release scope.

## Stable promotion and upstream

Review reliability first, then review HCI against that branch. Compare against the updated upstreams before proposing independent contributions. Keep native scan limitations and hardware evidence scoped to the exact tested combination. Evaluate BLE BMS and GATT coexistence, long-duration stability, radio-loss recovery, reboot persistence, physical `NotReady`, GUI v2 and VRM attributes before selecting a stable revision. Record the final recommendation, rollback evidence, publication audit and local private audit with the candidate SHA. [Validation status](PROJECT_STATUS.md) · [Contribution workflow](../CONTRIBUTING.md)
