# Document profile baseline for #720

The [#721](https://github.com/MRDK80/allonym/issues/721) baseline uses
[8577cbc](https://github.com/MRDK80/allonym/commit/8577cbca1b79ccde186509b7c3a19bdba38e905d).
A later [format matrix](INSTALLATION.md#document-formats) describes the profiles
verified in #726. See the [acceptance results](https://github.com/MRDK80/allonym/issues/726#issuecomment-8283363238)
for separate extraction and detection measurements. The tables and proposals
below record the #721 baseline at the time of its audit.
A refusal outside an accepted profile is expected. Only protected text reviewed
by the operator may leave the device. Office files, previews, transcripts,
manifests, paths and restored results stay local.

## Reproduce and compare

Use Python 3.11 or 3.12 with the development, OCR and PDF extras. Run
`pytest -q tests/test_document_profiles.py` from the checkout. Record the SHA,
platform, dependency versions, passed, failed and skipped cases. A skipped case
is unmeasured. Use two isolated checkouts with the same test and dependency
versions to compare changes. Keep the original examples and record any
intentional change in expectations against its approved ADR.

The [corpus](../tests/test_document_profiles.py) builds synthetic documents
in temporary directories. It uses existing producer helpers. Expected values
are literal facts defined independently of parser output. The PDF examples
exercise the real local workers. A controlled TSV response stands in for
Tesseract and a callback simulates the review decision.

| Profile | Accepted example | Refused examples |
|---|---|---|
| [DOCX](ADR-595-local-docx.md) | Letter with a blank paragraph and an email split across runs | Price table, hidden run, deleted text, unreferenced footer part |
| [XLSX](ADR-599-local-xlsx.md) | Sparse register with an explicit empty string and leading zeros | Hidden row, merged heading, numeric cell, formula with cached result, second visible or hidden sheet |
| [Digital PDF](ADR-598-local-pdf-text.md) | Two lines in a single column | Cancellation, two pages, invisible text |
| [Scanned PDF](ADR-620-local-pdf-scan-ocr.md) | One full-page JPEG, two confirmed lines | Cancellation, two pages, score 69, omitted line rejected by reviewer despite score 96 |

### Baseline on Linux, Python 3.12.3

- **Extraction and review.** Match all 3 paragraphs, 4 address/string pairs
  and 2 digital lines exactly and in order (9/9). Separately match both
  controlled OCR lines (2/2). Real OCR accuracy is unmeasured.
- **Detection.** One synthetic email per accepted input. Four correct
  substitutions, zero missed or extra substitutions. Compare the entire
  protected projection. These counts describe only the four examples.
- **Restoration.** Four exact round trips. Compare paragraphs or cell addresses,
  types and values for Office, and confirmed text for PDF. Formatting, ZIP
  bytes and PDF reconstruction are outside the comparison.
- **Refusal.** 17/17 returned `BLOCKED`, preserved the source and left no new
  workspace artifacts or protected Office output. Two-page scans stopped
  before OCR. A high score alone cannot detect an omitted line. The reviewer
  must compare the complete page with the transcript.

## Baseline limits and proposals at the time of #721

Each row below describes a separate proposal for owner review before
implementation. Keep [local TEMP](ADR-657-local-digital-pdf-temp.md),
[OCR TEMP](ADR-629-local-ocr-temp.md), [opened input checks](ADR-658-opened-input.md)
and independent output validation. Reject the entire document if any part is
unaccounted for. Keep aggregate budgets across all pages or sheets.

- **#722.** Three DOCX parts, up to 2,000 paragraphs, 16,000 fragments and
  16,384 code points per paragraph. Start with rectangular tables without
  merges or nesting. Bind each value to its row, cell and paragraph. Decide
  section headers and footers separately. Keep revisions, fields, comments,
  links, hidden content and embedded objects blocked.
- **#723.** One visible Sheet1, inline or shared strings, 2,000 rows,
  64 columns, 8,192 cells, 4,096 code points per cell and 1 MiB projected JSON.
  First add multiple visible text sheets with stable sheet order and cell
  identity. Decide typed values separately. Reject hidden sheets and columns,
  formulas, cached results, comments and external references.
- **#724.** One canonical nine-object page, fixed font, 40 lines of up to
  72 glyphs, 16 KiB content stream and 10 seconds for the worker. First
  preserve these layout restrictions across multiple pages with explicit
  page boundaries, independent reading and full review. Evaluate additional
  fonts separately. Block ambiguous order, forms, annotations and layers.
- **#725.** One five-object page, one baseline JPEG, up to 4,096 pixels per
  side and 12 million pixels. Decode within 10 seconds, OCR within 15 seconds,
  minimum word score 70. Require a bounded total pixel and time budget,
  ordered confirmation of every page and a final snapshot check. Block mixed
  OCR layers, uncertainty, source changes and partial approval.

Office limits include 2 MiB each for ZIP and total decoded XML, 16 KiB per
control part, depth 8, 40,000 elements and 512 KiB of text. Both PDF modes
limit input to 10 MiB and transcript to 128 KiB UTF-8. Before accepting
expansions, repeat with real OCR on Linux and Windows, then check CLI, API
and installed packages in #726 and synchronize documentation in #727.
