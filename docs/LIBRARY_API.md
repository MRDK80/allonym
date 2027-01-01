# Allonym library API

This is the public integration contract, independent of the CLI. Use public
imports rather than internal modules. Executable quickstart, round-trip,
secret-blocking, untrusted-response and CLI/rotation scenarios are in the
[examples index](../examples/README.md). For current document profiles and
release-specific installation, see the [format matrix](INSTALLATION.md#document-formats).

Per the [language policy](LANGUAGE_POLICY.md), the canonical API reference and
public docstrings are English-only; no Russian API mirror is required. Main
Russian user journeys remain available through the bilingual examples guides.

## Public imports

```python
from allonym import (
    GatewayConfig,
    PreparedPayload,
    PrivacyGateway,
    PrivacyGatewayError,
    RestoreContext,
    RestoredPayload,
)
```

The package includes `py.typed`. Names outside top-level `__all__` are internal
and may change without notice. All supported exports are the six types above,
`ConfigurationError`, `DetectionError`, `IntegrityError`, `KeyStoreError`,
`RestoreError`, `StrictTokenError` and `__version__`. `__version__` is the package
version string, consistent with installed distribution metadata; importing it
is not an installation-readiness check.

## Lifecycle

The following sketch assumes an available allowed keyring with an existing key.
`profile_dir` is the operator-selected profile directory (a Path).
`text`, `correlation_id` and `external_processor` come from the consumer:

```python
gateway = PrivacyGateway(GatewayConfig(signing_profile_dir=profile_dir))

prepared = gateway.prepare(text, correlation_id=correlation_id)

# Manually review all of prepared.text. Proceed only if it is safe to share.
response_text = external_processor(prepared.text)

restored = gateway.restore(response_text, context=prepared.context)

gateway.discard(prepared.context)
```

The library does not invoke an external provider. Only the intended protected
`prepared.text` crosses that boundary, never the payload/context, manifest, route,
key material or restored text. Pseudonymization is reversible, not anonymity;
[detector limitations](detection.md) still apply. Arrange explicit `discard` in
application error handling (for example `finally`); the sketch does not guarantee
cleanup after exceptions. There is no `PrivacyGateway` context-manager API.

### Structured JSON

Pass `input_format="json"` to `gateway.prepare` to protect one JSON value.
`prepared.text` then contains a valid protected JSON document. The authenticated
local context selects structured JSON on `restore`. Returning the protected
document unchanged restores the original structure, scalar types, exact numbers
and decoded string values. The default `input_format="text"` uses plain text.

Invalid JSON or prepare input beyond the resource limits raises
`DetectionError` without a decision status. Policy refusals use the usual
`BLOCKED` or `PENDING` status. Invalid JSON responses raise `RestoreError`.
See [ADR-438](ADR-438-structured-json.md) for accepted documents, resource limits
and protection rules.

### Structured YAML

Pass `input_format="yaml"` to protect one document in the
[ADR-440 subset](ADR-440-structured-yaml.md). The authenticated local context
selects YAML restoration. The protected document uses YAML 1.2 flow syntax
with quoted string keys and values. With an unchanged protected response,
restoration preserves decoded keys, list order, scalar types and exact values.
Comments and presentation are discarded.

Invalid or oversized structured input raises `DetectionError` without a
decision status. Policy refusals use the usual decision statuses. Invalid
YAML responses raise `RestoreError`. The CLI exposes the same explicit format
through its command catalog.

### Strict CSV round trip

Pass `input_format="csv"` to protect one UTF-8 table with explicit headers
and comma-separated fields. The authenticated context binds the protected
cells and their order. The response may use different CSV quoting or record
breaks if the decoded table is identical. Editing a cell or reordering rows
or columns causes a strict refusal. This check also applies when token
restoration is configured as lenient.

Review the protected table before handoff. The recovered table contains
sensitive plaintext. See [ADR-596](ADR-596-strict-csv.md) for accepted
documents, resource limits and refusal rules.

### Strict TSV round trip

Pass `input_format="tsv"` to protect one UTF-8 table with explicit headers
and literal tab separators. Cells cannot contain double quotes, tabs or
line breaks. Backslashes are literal. The authenticated context binds
all protected cells and their order. A response may use uniform CRLF or
LF and an optional final record break. Changed cells, headers or ordering
cause a strict refusal, even when token restoration is configured as lenient.

Review the protected table before handoff. The recovered table contains
sensitive plaintext. See [ADR-597](ADR-597-strict-tsv.md) for accepted
documents, resource limits and refusal rules.

## Minimal local DOCX

Call `PrivacyGateway.prepare_docx(path, output_path=protected_path)` for the
three-part [ADR-595 profile](ADR-595-local-docx.md), extended by
[ADR-722](ADR-722-docx-tables.md) to accept simple rectangular tables.
Each table cell contains one paragraph, possibly empty. The projection lists
body paragraphs and table cells in order. The new protected DOCX
stays local. Only `PreparedPayload.text` is eligible for handoff after operator
review. To restore, call `restore_docx(response, context=prepared.context,
output_path=restored_path)`. A `Path` selects a local minimal DOCX and a
`str` supplies the exact protected text. Paragraph-only files retain route
2.5. Table documents use route 2.7 and bind the layout. The signed route
refuses an edited projection or changed response layout before reading the
manifest. The restored DOCX contains sensitive
plaintext and stays local. DOCX output paths must end in `.docx`. Library
output files are created without replacing existing paths.

The CLI exposes the equivalent human-only `prepare-docx` and `restore-docx`
commands. A local plain-text response file can be selected explicitly on restore.

## Minimal local XLSX

Call `PrivacyGateway.prepare_xlsx(path, output_path=protected_path)` for the
[ADR-599](ADR-599-local-xlsx.md) and [ADR-723](ADR-723-local-xlsx-sheets.md)
profiles. They accept one to eight visible text sheets with canonical names
`Sheet1` through `Sheet8` in order. Prepare writes a new protected XLSX. Review
the entire `PreparedPayload.text` projection before handing it to a provider.
A single sheet uses JSON records `[address, text]` and signed route 2.6. A
multi-sheet workbook uses records `[sheet, address, text]` with one-based
integer sheet numbers and signed route 2.8. The workbook and the restore
context stay local.

Call `restore_xlsx(response, context=prepared.context, output_path=restored_path)`
with a local minimal workbook (`Path`) or its protected JSON projection
(`str`). The signed route refuses edited sheet order, coordinates or values before
reading the manifest. The returned `RestoredPayload.text` is the restored JSON
projection and contains sensitive values. Keep it and the restored workbook
local. Both methods require a local `.xlsx` destination and refuse to replace
an existing file. Use trusted local filesystems for the input, outputs and
configuration. Direct network and device paths are refused. Keep mapped
drives, filesystem mounts and path aliases under local operator control.

The equivalent human-only CLI commands are `prepare-xlsx` and `restore-xlsx`.
Prepare writes the protected JSON to `prompt.txt` and the local workbook to
`protected.xlsx`. On restore, use `--response-format json` for a file
containing the protected projection. Opening a workbook for review and
saving it in a spreadsheet application are separate operations. The
application may add XLSX parts outside the accepted profile when saving.

## Local digital PDF input

`PrivacyGateway.prepare_pdf(path, review=...)` accepts one local digital PDF
matching the narrow [ADR-724 profile](ADR-724-multipage-digital-pdf.md). Install
the optional `allonym[pdf]` extra for local extraction and rendering. The
profile accepts one to eight pages with one visible RU/EN text column per page,
the fixed font and a single PDF revision. Scans and mixed text/image pages
are refused. Office exports are accepted only when they match this specific
profile. A temporary root that cannot be verified as local causes
`DetectionError` with status `BLOCKED` before the source is read. The default
result workspace uses the verified root. See [ADR-657](ADR-657-local-digital-pdf-temp.md).

The caller supplies a trusted local callback receiving one `PdfReview` per
page, in source order. Each review contains `png` (the complete rendered page),
`transcript` (its verified text), `page_number` (one-based) and `page_count`.
The callback must compare the complete page and transcript before returning
literal `True` for every page. The library refuses the entire document after
any failed extraction, unconfirmed page or changed input. Treat the callback
input as sensitive and keep it local. Never log it or send it to a provider.

The confirmed page transcripts are joined with one blank line between pages.

After a successful call, review the complete protected `PreparedPayload.text`
before handoff. Pass the protected response to `PrivacyGateway.restore` with
the original context and release it with `discard`. Restoration returns text.
The CLI equivalent is `prepare-pdf`, which uses a local Tk review window and
writes a protected text prompt with the standard signed local artifacts.

## Local PDF scan input

`PrivacyGateway.prepare_pdf_scan(path, config=..., review=...)` accepts a local
PDF with one full-page JPEG scan per page in the
[ADR-737 profile](ADR-737-page-by-page-pdf-scan-ocr.md). Install `allonym[ocr]` and
provide an `ImageOCRConfig` for the pinned Tesseract executable and Russian and
English language data. The CLI uses a local Tk review window when invoked as
`prepare-pdf-scan FILE --ocr-config CONFIG`.

The trusted callback receives an `ImageReview` containing the complete raster
used for local OCR and its proposed transcript. For multiple pages it is called
once per page, in order, and receives a `PdfScanReview` with `page_number`
(one-based) and `page_count` in addition to the existing fields. Confirm only
after comparing the entire page and transcript, including line order and any
missing regions.
Keep the callback input local. An unreadable or uncertain region, a rejected
review, or a changed source prevents publication of the whole scan. A PDF
with both a raster and an embedded text layer is outside this profile.
Review time is separate from local per-page worker timeouts. The source snapshot
is limited to 64 MiB and active OCR workspace files to 128 MiB. The complete
transcript and protected text must each fit the 512 KiB signed restore text
budget. Page transcripts are joined with one blank line between pages.

Review the returned protected `PreparedPayload.text` before external handoff.
Use the existing signed `restore` route and `discard` to release the context.
Preparation and restoration return text. The original scan and raster stay local.

## Local image input

`PrivacyGateway.prepare_image` accepts a single local PNG/JPEG and an explicit
`ImageOCRConfig` and review callback. It performs local recognition and returns
the existing `PreparedPayload` only after a trusted reviewer confirms the
complete image transcript. The callback's `ImageReview` is sensitive and local.
Review the protected text before handoff. See [local image OCR](image-ocr.md)
for configuration, refusal conditions and the review contract.

## Immutable models

| Model | Fields | Purpose |
| --- | --- | --- |
| `GatewayConfig` | routing_config_path, entities_config_path, workspace_dir, strict, keep_artifacts, signing_profile_dir | Instance configuration |
| `PreparedPayload` | text, context, correlation_id, token_count | Protected text and local restoration context |
| `RestoredPayload` | text, correlation_id, tokens_restored, tokens_missing | Sensitive restored text and counts |
| `RestoreContext` | No public data fields | Opaque reference to protected artifacts |

Their repr does not reveal text, source values, token names or protected-artifact
contents. Correlation identifiers are consumer input: do not put sensitive values
in them. No public candidate list, duplicate counter or warning list is added by
this reference.

## Restoration context

- **Opaque:** no plaintext, keys, ciphertext, manifest contents or internal
  detector/tokenizer structures are exposed as public data fields.
- **Serialization:** `context.to_token()` and `RestoreContext.from_token(token)`
  transfer references, format version and authentication code. Current format 2;
  version 1 from 0.4.0 is rejected with `RestoreError` (ADR-34). Parsing alone does
  not authenticate authority; checks precede the operation relying on the token.
- **Restart:** context works while the protected artifacts remain and the required
  key is available. Resource release does not require a key.
- **Reuse:** repeated restore does not change artifacts and is idempotent for the
  same inputs and relevant environment.
- **Explicit removal:** the consumer calls `gateway.discard(context)`; delayed
  external responses prevent automatic deletion. With `keep_artifacts=True`,
  artifact removal remains entirely the consumer's responsibility.
- **Ownership:** valid owned context can remove its workspace. Modified/foreign/
  out-of-base context raises `RestoreError` without granting recursive-deletion
  authority. A repeated call after removal is idempotent and does not raise.
- **Pinned traversal:** a descriptor/handle pins the workspace; traversal begins
  from that object and child names resolve relative to pinned parents. Unproven
  pinning fails closed with `RestoreError`; `.pgw-quarantine-*` may remain.
- **Threat assumptions:** this protects against forged serialized context and
  parent-namespace replacement within the accepted model, not a same-OS-identity
  actor with direct workspace/.pgw-owner access or OS authority to delete/rewrite
  the target. Error messages exclude owner secrets, artifact contents and paths.
- **Isolation:** each preparation has its own work subdirectory.

Protect tokens and artifacts like the source document; do not send context to the
provider. See [security](SECURITY.md) and ADR-34 amendments for residual limits.

## Workspace and threads

With `workspace_dir=None`, the library creates/owns an owner-only temporary
workspace. With an explicit base it creates a separate child for each preparation.
Protect access to that base and its artifacts. Explicit discard manages lifecycle;
there is no implicit automatic deletion after an external response.

One PrivacyGateway instance may be used by multiple threads: it retains no mutable
operation state between calls, reloads routing per call, requests keys for each
operation and uses disjoint workspaces. Frozen models can be passed between
threads. This is not a cross-process keyring-rotation transaction guarantee.

## Signing profile and legacy archives

Pass an owner-controlled profile directory outside the artifact workspace in
`GatewayConfig(signing_profile_dir=...)` for signed prepare and restore.
A missing or invalid profile raises `ConfigurationError`. Missing private
keys or a failed key store raise `KeyStoreError`. Authentication failure
raises `IntegrityError` before any restored text is returned. For one trusted
legacy archive use `gateway.restore(text, context=context, legacy_unsigned=True)`.
This accepts only 1.0–1.2 and never activates automatically.

## Strict mode and fail closed

- `prepare` returns no protected payload when a secret, blocking rule or failed
  independent validation rejects the result; it raises `DetectionError` and invokes
  artifact cleanup under the documented cleanup limits.
- `restore` verifies protected-artifact integrity before returning plaintext;
  integrity failure raises `IntegrityError`.
- Default `strict=True` rejects unknown/malformed response tokens with
  `StrictTokenError`, returning no plaintext.
- Only explicit `GatewayConfig(strict=False)` enables lenient restoration,
  leaving unacceptable candidates unchanged.
- A missing response token is not an error by itself; it increments `tokens_missing`.

## Plain-text restore size limits

For ordinary text, the response string supplied to `restore` and the restored
text each have an inclusive limit of 524,288 bytes when encoded as UTF-8. A
leading U+FEFF in the supplied string contributes to that count. These limits
apply in both restoration modes, including explicitly selected legacy archives.
An oversized response or result, or a response that cannot be encoded as UTF-8,
raises `RestoreError` without returning plaintext. For an accepted input,
strict token rejection takes precedence over the result size check.
See [ADR-669](ADR-669-plain-text-restore-limits.md).

## Public exceptions

| Class | Meaning |
| --- | --- |
| `PrivacyGatewayError` | Base public library error category |
| `ConfigurationError` | Invalid configuration or unavailable workspace |
| `DetectionError` | Fail-closed preparation; neutral decision `status` attribute |
| `KeyStoreError` | Missing key, unavailable store or disallowed backend |
| `IntegrityError` | Protected-artifact integrity/authentication failure |
| `RestoreError` | Invalid context or restoration cannot complete |
| `StrictTokenError` | RestoreError subclass for unacceptable response tokens |

If `PrivacyGateway.prepare()` cannot load detector or routing settings, it
raises `ConfigurationError` with the message `Invalid configuration.` When the
YAML parser reports a reliable position, the message also includes the
one-based line and column.

For the same settings error, `prepare_image()`, `prepare_pdf()`,
`prepare_pdf_scan()`, `prepare_docx()` and `prepare_xlsx()` raise
`ConfigurationError` with a format-specific message and no parser position.
For example, `prepare_pdf()` reports `PDF preparation configuration failed.`
Use the exception class to handle these errors. See
[ADR-661](ADR-661-configuration-diagnostics.md).

Some exceptions chain the original cause with `raise ... from exc`.
Public messages exclude plaintext, key material, ciphertext, token names and
manifest contents. This does not authorize exporting
an arbitrary traceback, internal exception cause or application diagnostics.

## Consumer error handling

`text` and the `handle_*` functions below are application-provided placeholders:

```python
from allonym import (
    DetectionError,
    IntegrityError,
    KeyStoreError,
    PrivacyGateway,
    PrivacyGatewayError,
    StrictTokenError,
)

gateway = PrivacyGateway(GatewayConfig(signing_profile_dir=profile_dir))

try:
    prepared = gateway.prepare(text)
except DetectionError as exc:
    handle_blocked(exc.status)
except KeyStoreError:
    handle_key_problem()
except PrivacyGatewayError:
    handle_unexpected()
```

On restoration distinguish artifact problems (`IntegrityError`) from unacceptable
provider tokens (`StrictTokenError`). The snippet illustrates preparation errors;
if preparation succeeds, the consumer still owns the context and must release it.

## Relation to CLI

The library and CLI share internal pipelines but have independent contracts.
CLI exit codes do not apply to library calls: library failures use exceptions.
Changing documentation language does not change signatures, imports, exception
hierarchy, strictness or context formats.
