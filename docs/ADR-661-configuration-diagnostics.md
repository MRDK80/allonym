# ADR-661. Configuration error diagnostics

Accepted on 29 December 2026 for #661.

## Decision

For existing detector and routing configuration loading errors, ordinary text CLI
and the public Library API exception message use the fixed category
`Invalid configuration.` An optional `Line N, column M.` follows only when the
YAML parser supplies a reliable problem position; both numbers are one-based.
Otherwise no position is reported. No file path, configuration value, document
content or original parser message appears in these public messages.

The CLI keeps exit code 3 and the existing JSON 1.0 `configuration_error` code,
type and message. The Library API keeps `ConfigurationError`. This decision
changes human-facing configuration error text; it does not add public fields or
new interfaces. Other error categories and established private document format
messages retain their existing handling. Parser positions do not imply positions
for all schema-validation errors.

The public exception message is the boundary. An arbitrary traceback, internal
exception cause or application diagnostic is not approved for transmission, as
specified in `LIBRARY_API.md`. Synthetic tests cover both loaders and public
surfaces, with and without a parser position, and assert that input markers do
not appear in public messages or captured logs.
