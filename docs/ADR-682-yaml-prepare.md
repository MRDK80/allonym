# ADR-682. Reuse a checked YAML source within one prepare call

Accepted by the owner for #682 under roadmap #688.

## Decision

The CLI and Library API validate a structured source before loading the
signing profile or requesting a key. For YAML, keep the resulting tree in a
private, single-use object bound to the exact input string for that call.
The object creates its own tree through the existing source parser, including
the canonical size check. A YAML null root is a valid result.

The pipeline may consume this object only for its matching YAML source.
A direct call with just a string still validates the source independently.
Discard any unconsumed tree on early return, failure or cancellation. There is
no cache or shared per-process state. Keeping the tree live while waiting for
a key is a memory cost, especially with concurrent requests.

[ADR-440](ADR-440-structured-yaml.md) continues to govern input limits,
syntax, scalar types and restoration. Independently parse the exact serialized
protected output and verify it against the source before publication.
The public API, other formats and artifact formats are unchanged.
