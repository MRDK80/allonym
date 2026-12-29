# ADR-658. Check the opened input before reading it

Accepted on 29 December 2026 for [#658](https://github.com/MRDK80/allonym/issues/658).

## Decision

A path supplied for text or structured input must identify a regular file.
A path check alone only describes the object at the time of that check.
Validate the type of the opened object before reading any bytes and read
from that same handle. Refuse an unsupported or unverifiable object without
waiting for a special file to supply data. Close the handle on all paths.
A refusal must leave no new output or protected artifacts.

Keep the early regular-file check, including on platforms without a
nonblocking open flag. Request nonblocking open where available and
binary mode where required. The descriptor check still runs before the
first read. This rule covers waiting for data from unsupported objects.
Ordinary file opens and reads remain subject to filesystem latency.

Keep the existing per-format byte limits. Bound the read itself even when
the reported size fits. Reading one extra byte distinguishes an input at
the limit from an oversized one. Reject the latter before decoding or
publishing any part of it.

The existing explicit standard input mode (`-`) continues to accept a
stream wherever supported. Apply the same byte bound without requiring
a regular file or taking ownership of the caller's stream. Preserve the
existing format selection, encoding, BOM handling and line endings.

## Compatibility and verification

Keep the existing rules for supported file extensions and for in-memory
Library API values. The shared CLI reader applies the opened-file check to
response paths with their existing limits and error mapping. Changes to
restoration limits belong to #669. Existing document and image readers
already check the opened file and apply their own bounds.
On Linux and Windows check ordinary files, standard input, exact limits,
one byte over, and refusal without output. Include mixed line endings and
a test where the opened object fails the regular-file check. Use synthetic
fixtures and bounded tests for platform-specific behavior.
