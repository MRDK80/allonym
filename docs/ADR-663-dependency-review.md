# ADR-663. Monthly and pre-release dependency reviews

Accepted on 29 December 2026 for [#663](https://github.com/MRDK80/allonym/issues/663).

## Decision

The Allonym dispatcher assigns a responsible maintainer for each monthly
dependency review and for a review before every planned release. Record
the assignee, date, exact source commit and release candidate when relevant.
The monthly review tracks changes between releases. The pre-release review
checks the versions resolved for the candidate being considered.

## Review procedure

1. Use the [dependency contract](DEPENDENCIES.md) and the supported Python
   and OS matrix in [CONTRIBUTING.md](../CONTRIBUTING.md). Build the wheel
   and sdist from the recorded source. Keep build and review tools separate
   from installed runtime environments.
2. Install the base wheel and the OCR and PDF extras in separate clean
   environments. Record Python, OS, pip, direct and transitive versions,
   build tools and system components separately. Check dependency consistency,
   imports and CLI startup outside the source tree. Record any untested cells.
3. Compare each snapshot with the previous one for the same platform,
   interpreter and profile. Record the outcome even if nothing changed.
   Distinguish availability of a published wheel from a successful install.
4. Review relevant supplier guidance. Propose dependency changes separately
   with evidence for affected profiles and follow the normal approval and
   verification process. The review itself changes no pins or release state.

Keep detailed records private. Public summaries contain only checked
versions and outcomes. Handle sensitive information under
[SECURITY.md](../SECURITY.md).
