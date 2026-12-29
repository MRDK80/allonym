# ADR-669. Plain-text restoration size limits

Accepted on 29 December 2026 for [#669](https://github.com/MRDK80/allonym/issues/669).

## Decision

Limit both the response and the restored result to 524,288 bytes (512 KiB),
inclusive, for plain-text restore. Apply the limits to signed routes and
explicitly selected legacy 1.0–1.2 archives in strict and lenient mode. The
existing format-specific contracts govern structured and special routes.

The CLI continues to bound bytes read from a regular file or stdin before
decoding, including a UTF-8 BOM if present. See [ADR-658](ADR-658-opened-input.md).
A read refusal uses `InputError`, process exit 3 and JSON `input_error`.
Library callers supply a decoded string. Measure its UTF-8 representation,
including any U+FEFF still present in the string. A response over the limit or
a string that cannot be encoded as UTF-8 raises the public `RestoreError`.
Keep artifact and key verification ahead of token processing.

After verification and token classification, compute the restored UTF-8 size
from the response and every known token occurrence, accounting for both
expanding and contracting substitutions. Refuse an oversized result before
constructing it or starting output. CLI result size refusal uses process exit 3
and JSON `restore_error`. Library result size refusal raises `RestoreError`.
Diagnostics contain no response text or restored values. A refusal publishes no
plaintext and leaves an existing output file intact, even with `--overwrite`.

For an accepted input, an unacceptable token still produces the existing strict
rejection (CLI exit 5 and `strict_restore_error`, Library API `StrictTokenError`)
before the restored-size check. Lenient handling of unknown or malformed
candidates remains the same inside the limits.

## Compatibility and verification

The CLI read boundary and JSON 1.0 schema keep their existing contracts.
Previously accepted oversized API responses and oversized plain-text results
are now refused. Check bilingual boundary cases on both entry points, including
the exact limit and one byte over, BOM accounting, expansion with real
substitutions, explicit legacy mode, and refusal without publication.
