# ADR-660. Routing selection and strict detector and routing YAML

Accepted on 29 December 2026 for [#660](https://github.com/MRDK80/allonym/issues/660).

## Decision

Previously an operator could supply a missing routing file and still get
the built-in rules. A successful run then gave no indication that the
selected rules had never been loaded.

| Operator selection | Required behavior for operations using routing |
| --- | --- |
| Omit `--routing` or use `GatewayConfig.routing_config_path=None` | Use the built-in routing defaults. |
| Supply a valid routing YAML file | Load and apply the selected configuration. |
| Supply a path to a missing, unreadable or invalid routing file | Stop with a configuration error before publishing any protected artifacts. |

Use the existing CLI configuration error and exit code 3, including
`configuration_error` in the applicable JSON error contract. The Library
API raises `ConfigurationError`. Keep the detector configuration lookup
and the explicit signing profile from [ADR-659](ADR-659-installed-profile.md).
The detector still requires its configuration when used.

## Detector and routing YAML

Both loaders accept a single UTF-8 YAML mapping. Preserve support for a
leading UTF-8 BOM, CRLF and ordinary nonrecursive anchors and aliases.
Use safe YAML loading. Require unique keys at every mapping level and
validate the supported fields, their types and allowed values before use.
Reject duplicate keys before a mapping can silently discard an entry.
Reject YAML merge keys (`<<`), unknown fields, recursive references and
values of the wrong type. Apply the same configuration error contract to
both loaders.

Use `{}` to select defaults in an explicit file. An empty document,
a document containing only comments and a root `null` are invalid.
Omit optional fields to inherit their defaults. For a mapping such as
`rules`, use an empty mapping instead of an explicit null value.

## Migration and verification

Callers that used a nonexistent path to request defaults must omit the
CLI option or pass `None` in the library. Callers that need custom routing
must supply a valid file. Replace empty or null routing
documents with `{}`. Remove `rules: null` or change it to `rules: {}`.
Expand merged mappings into explicit fields. Keep one intended value per
key, correct unknown names and use the documented types. Quote strings
that YAML would otherwise interpret as numbers or booleans. Check the
migrated profile using synthetic data before processing real input.

Test both interfaces with omitted routing, a valid file and an explicitly
missing file. Check exact restoration on success, stable error codes on
failure and absence of newly published artifacts. Exercise detector and
routing settings separately so routing defaults cannot mask a detector
configuration error.
