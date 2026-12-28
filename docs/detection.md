# Entity detection

[English](detection.md) | [Русский](detection.ru.md)

<!-- pgw-section: security-boundary -->
## Purpose and boundary

Detection is the diagnostic core: controlled text-input reading and deterministic
identification of potentially sensitive entities. It covers `.txt`/stdin with
encoding/size controls, regex and YAML dictionaries, metadata-only diagnostic
CLI output, synthetic unit tests and Linux/Windows support.

The `allonym detect` command has human-readable output; operational JSON mode is not
supported (ADR-150/ADR-151). Use `allonym --describe` for actual command/output-format
capabilities. Do not confuse JSON-like entity lines in a human report with a
versioned operational JSON envelope.

Other modules handle tokenization ([token format](token-format.md)), encryption/
keys/manifests, preparation and restoration. Allonym does not send text
to an external provider. Doctor's separately approved local D-Bus capability
queries are not external-provider calls; see ADR-113. See the
[pipeline architecture](ARCHITECTURE.md).

## Supported entities

### Regex detection

| Type | Pattern class | Confidence |
| --- | --- | --- |
| `EMAIL` | Email addresses | HIGH |
| `PHONE` | Russian/international telephone patterns | MEDIUM |
| `HOST` | IPv4 addresses and supported IPv6 addresses | HIGH |
| `ENDPOINT` | HTTP/HTTPS URLs | HIGH |
| `RESOURCE` | UNC, Windows drive and POSIX paths | HIGH |
| `DATE` | YYYY-MM-DD, DD.MM.YYYY, DD/MM/YYYY | HIGH |
| `AMOUNT` | Amounts with a currency symbol/word | MEDIUM |

### Internal secret findings

Secret values are not exposed in the public entity model:

| secret_kind | Pattern examples |
| --- | --- |
| `PASSWORD` | password/passwd assignment |
| `API_TOKEN` | api_token/api_key assignment or a supported Bearer credential |
| `PRIVATE_KEY` | PEM private-key header |
| `CONNECTION_STRING` | Server/Database connection-string pattern |

These are pattern classes, not exhaustive recognition of secrets. Multiline or
unknown formats and passwords outside keyword patterns can be missed.

<a id="network-coverage"></a>
### Network identifiers and Bearer coverage

[ADR-561](ADR-561-ipv6-and-bearer-intake.md) defines early recognition of
supported IPv6 addresses and Bearer credentials. [ADR-562](ADR-562-public-endpoint-notation.md)
defines a narrow exception for public demonstration notation.

Verification SHA: `dffe736c1f2d5ec2e6951e673d4e499bf97db1a0`. These synthetic
inputs gave the same outcomes in plain text and as string values in JSON
and YAML with an explicitly selected format for `prepare`. The adjacent public
field in both structured formats retained its value. Detection results are from
`allonym detect`, which reads the source as text and reports finding metadata.
The preparation results use default detector and routing settings.

| Synthetic input or field value | Finding from `detect` | Outcome from `prepare` |
| --- | --- | --- |
| `192.0.2.17` | `HOST` | Replaced by `[HOST_1]` |
| `2001:db8::1` | `HOST` | `BLOCKED`, no protected output |
| `https://example.test/public` | `ENDPOINT` | Replaced by `[ENDPOINT_1]` |
| `https://[2001:db8::1]:8443/status` | `HOST` on the IPv6 address | `BLOCKED`, no protected output |
| Bearer credential in an `Authorization` header | `HOST` with `secret_kind: API_TOKEN` | `BLOCKED`, no protected output |
| `hxxps://example.test/public` | No finding | Preserved as written |
| `Bearer example.` | No finding | Preserved as written |

The documented IPv6 profile covers complete supported addresses, including
compressed and bracketed notation. Interface zones and CIDR are outside
that profile. Public demonstration notation is limited to the exact host and
path, with the boundaries defined in ADR-562. The independent output validator
can still refuse a document even when the detector lists no findings. Review
all protected text before sharing it. See the [synthetic regression tests](../tests/test_detection_validation_gaps.py).

### YAML dictionary entities

`PERSON`, `ORG`, `SYSTEM`, `PROJECT`, `DEPARTMENT`, `ROLE`, `ENVIRONMENT`.
Dictionary values must be synthetic. Matching is exact case-insensitive occurrence,
not NER. `DOCUMENT` is additionally detected only under the explicit private
text labels and JSON/YAML field names in [ADR-519](ADR-519-explicit-document-context.md).
The entire marked value, including indented continuation lines or a structured
multiline scalar, is one finding. Public document numbers are not inferred from
their shape.

<a id="contextual-coverage"></a>
### Contextual coverage for names, metrics and durations

[ADR-556](ADR-556-contextual-residual-protection.md) defines explicit private
labels for `PERSON`, `METRIC` and `DURATION`. An unlisted name can receive a
`PERSON` token with a supported private label. A name, a percentage or a
time unit alone does not activate these rules. Dictionary and other
detectors still apply to public and unmarked values.

Verification SHA: `66378249a26d9c178623e466ea0e72322f4de0a4`. The examples use
synthetic inputs, default detector and routing options and an empty dictionary.
Each public control kept its value in the tested case. Coverage on real data
was not measured.

| Type and evidence | Text that produces a token | Public text with the same value | JSON/YAML string fields that produce a token | Public field alongside |
| --- | --- | --- | --- | --- |
| `PERSON` ([tests](../tests/test_private_person_context.py)) | `Private internal person: Fictional Arden` / `Секретный internal person: Вымышленная Соколова` → `[PERSON_1]` | `Public example: Fictional Arden` / `Public example: Вымышленная Соколова` | `private_person` with `"Fictional Arden"` / `секретное_лицо` with `"Вымышленная Соколова"` | `public_person` with `"Story Character"` / `"Героиня Рассказа"` |
| `METRIC` ([tests](../tests/test_private_metric_context.py)) | `Private metric: 62.5%` / `Внутренний показатель: 62,5 %` → `[METRIC_1]` | `Public tutorial: 62.5%` / `Публичный пример: 62,5 %` | `private_metric` with `"62.5%"` / `internal_metric` with `"62,5 %"` | `public_metric` with `"44%"` / `"44 %"` |
| `DURATION` ([tests](../tests/test_private_duration_context.py)) | `Private duration: 17 days` / `Внутренний срок реакции: 17 дней` → `[DURATION_1]` | `Public tutorial: 17 days` / `Публичный пример: 17 дней` | `секретный_срок` with `"17 days"` / `внутр_срок` with `"17 дней"` | `public_duration` with `"4 hours"` / `"4 часа"` |

Text rules use a supported label at the start of a line followed by a colon.
They cover one value on that line and preserve the label and final period.
For JSON/YAML, explicitly select the format at preparation time. The
structured rules act on exact private field names, matched without regard
to case, and protect the decoded nonempty string, including internal
newlines. An empty string produces no contextual token. Numbers, booleans,
null and containers under those private keys are refused.

`allonym detect` scans text and reports findings as metadata. Structured-field
rules run in `prepare` with the explicit JSON/YAML format, including through
the [Library API](LIBRARY_API.md). A finding in diagnostics does not establish
that preparation can produce a payload. Conflicting marks, disallowed routing
or a failed independent check refuse preparation without a protected payload.
At the verified SHA the independent check refuses the tested JSON/YAML
fields `секретный_показатель` and `внутр_показатель` with `"62,5 %"`, and
`private_duration` and `internal_duration` with `"17 days"`. The contextual
rules recognize these keys. The independent check refuses them even with
an empty string. Review the complete protected text before every handoff.

<a id="financial-identifiers"></a>
### Tax and banking identifiers

Set `financial_identifiers: true` in the detector's `entities.yaml` to enable
the profile in diagnostic detection and preparation. It is off by default.
The standard routing rules allow these tokens. A custom routing allowlist
must include the types it allows `prepare` to substitute.

| Scope | Supported fields and checks |
| --- | --- |
| Russia | Organization and individual INN (`RUINN`, 10 or 12 digits with check digits), KPP (`RUKPP`, nine characters), and bank BIK (`RUBIK`, nine digits). Settlement and correspondent accounts (`RUACCOUNT`, `RUCORR`) have 20 digits. With a uniquely paired BIK, the account key is checked. |
| United States | EIN (`USEIN`, nine digits with an optional hyphen after the first two), ABA routing number (`USABA`, nine digits with a checksum), and account number (`USACCOUNT`, up to 17 ASCII letters and digits with at least one digit). |
| United Kingdom | Sort code (`UKSORT`, six digits, optionally grouped in pairs with spaces or hyphens) and account number (`UKACCOUNT`, eight digits). UK bank-specific modulus checks are outside this profile. |
| International | IBAN (`IBAN`, country-specific length and BBAN structure from the pinned Swift registry, plus MOD 97) and SWIFT BIC (`SWIFTBIC`, eight or eleven alphanumeric characters with a recognized country code, including `XK`). |

Numeric account values can use the permitted internal spaces or hyphens.
Printed IBANs can use space-separated groups of four with a shorter final
group. IBAN and BIC matching accept ASCII letter case variants.

The profile works on labelled fields with their values on the same line.
The language of a label and the jurisdiction of its value are separate.
`Russian Tax ID` can identify a Russian INN in an English invoice.
`Tax ID` and `Account number` alone are insufficient. Any cue used to
resolve them must belong to the same party or bank block. A new block starts
at a blank line or a recognized party, bank or payment header. An IBAN or
SWIFT BIC prefix applies to that code and does not resolve nearby fields.

With the profile active, a clearly supported field that has an invalid value
or conflicting context blocks `prepare`. The independent validation pass
also checks that the expected source fields were actually replaced. Generic
fields with insufficient context and order numbers do not receive financial
tokens. Other detectors still apply to their text. The same digits can
therefore remain visible in an order field and be replaced in a financial
field. Only value spans are replaced. Labels and outer delimiters stay in
the document. Restoration uses the exact original spelling and separators.

Checks establish format plausibility. Issuer and account existence are
outside the profile. SSN, ITIN, payment cards, additional national formats
and multiline fields are outside its scope. The
[ADR](ADR-488-financial-identifiers.md) defines the full format matrix, and
the [RU/EN example](../examples/README.md#financial-identifiers-demo) shows a
local signed round trip and both ambiguity outcomes.

## Cross-platform paths

RESOURCE patterns operate on text, not filesystem access. UNC `\\server\share\dir`,
Windows `C:\path\to\file` and POSIX `/opt/app/data/file` can be recognized regardless
of the host OS. CI uses Ubuntu/Windows; recognition of POSIX/macOS-style text is
not proof of a macOS runtime CI matrix.

<a id="resource-coverage"></a>
### Path coverage and local restoration

Verification SHA: `ed4cdc9d851a7cc28915a538d8a672265c5fe335`. The table
compares synthetic inputs in plain text and as string values in JSON and YAML.
Preparation used default routing and an explicit format for each document.

| Input or string value | Finding from `detect` | Outcome from `prepare` |
| --- | --- | --- |
| `\\synth-server\share\docs\report.txt` | `RESOURCE` in text and YAML; no finding in the tested JSON serialization | `[RESOURCE_1]` in all three formats |
| `C:\SyntheticData\report.txt` | `RESOURCE` in text and YAML; no finding in the tested JSON serialization | `[RESOURCE_1]` in all three formats |
| `/opt/synthetic-app/config/settings.yaml` | `RESOURCE` | `[RESOURCE_1]` |
| `https://example.test/public/files` | `ENDPOINT` | `[ENDPOINT_1]` |
| `15/04/2026` | `RESOURCE` on `/04/2026` | Text: `15[RESOURCE_1]`; JSON/YAML: `BLOCKED`, no protected output |
| `2026-04-15` | `DATE` | `[DATE_1]` |
| `3/4` | No finding | Preserved as written |

`detect` reads raw source text, including escaped backslashes in JSON.
Structured preparation analyzes decoded string values. In the slash-date
example, `RESOURCE` takes priority over `DATE` on the overlapping range.
Structured preparation refuses the scalar when the selected findings leave
part of the required range uncovered. The two-segment POSIX rule therefore still
allows this overlap.

With an unchanged protected response, signed local `restore` returned the
original text exactly and restored the JSON/YAML structure, scalar types and
decoded values. The checks use synthetic path strings and do not open those
files or shares. Review the entire protected output before sharing it.
See the [cross-platform tests](../tests/test_detector_crossplatform.py),
[Library API](LIBRARY_API.md#structured-json) and
[overlap rules](#overlap-resolution).

## Limits and false negatives

Regex does not verify that a domain, telephone number or other object exists.
Dictionaries are a deliberately limited MVP, not NER. False positives and false
negatives are possible; diagnostic output is not a disclosure authorization.
Encoding is not guessed. POSIX patterns require at least two segments (`/a/b`)
to reduce false matches on fractions/dates. Indirect identification from context
and combinations of fields remains possible. Pseudonymization is reversible,
not guaranteed anonymization.

## Overlap resolution

Choose lower numerical priority first, then a longer match, then smaller `start`.
Do not create duplicate findings at the same position.

| Priority | Type |
| --- | --- |
|0 | PRIVATE_KEY, CONNECTION_STRING, API_TOKEN, PASSWORD |
|1 | ENDPOINT |
|2 | EMAIL |
|3 | RESOURCE |
|4 | HOST |
|5 | PHONE |
|6 | AMOUNT |
|7 | DATE |
|8 | Dictionary entities |

## Output safety

Diagnostic stdout/stderr excludes original input/entity values. `fingerprint`
is the first 12 hex characters of SHA-256 over the UTF-8 value, not encrypted data
or proof of anonymity. Models' repr/str do not expose values. Keep any diagnostic
metadata within the documented trust boundary; the external payload is only the
intended protected text, not arbitrary diagnostics.

`allonym detect` does not create `READY` and offers no legal safety guarantee. It is
technical diagnostics, not permission to send the original document. See the
[security model](SECURITY.md) for preparation, restoration and residual risks.
