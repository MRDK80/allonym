# ADR-722. Rectangular tables in minimal local DOCX

Accepted for implementation on 2026-12-31 under [#722](https://github.com/MRDK80/allonym/issues/722).
Baseline [9d2f4c3](https://github.com/MRDK80/allonym/commit/9d2f4c3ef3cf5f0ec837462545e0f53d1c186142).

## Why layout matters

[ADR-595](ADR-595-local-docx.md)
joins runs within each paragraph. A single email split over several runs
already round-trips. The ADR-595 reader accepts paragraphs only.

Four paragraphs, a 2 by 2 table, a 1 by 4 table and a paragraph followed
by two cells and another paragraph can yield identical lines. A receiver
cannot recover the block boundaries from those lines alone. Preserve
the layout locally for exact recovery and keep the provider contract.

## Accepted subset

Keep the three-part package and all package, XML and local file restrictions
of ADR-595 and ADR-658. Allow paragraphs and top-level tables in body order.
For each table require at least one row and a uniform width from 1 to 64
cells. Each cell has exactly one paragraph, possibly empty. Preserve edge
spaces, blank cells including trailing blanks, split text runs and Unicode
under the existing text rules. Reject an entirely blank document.

Allow only plain tbl/tr/tc containers around the existing paragraph grammar.
Accept an optional single leading tblGrid containing exactly one empty
gridCol per column. For a table without a grid, derive width from the
first row and verify every row. Reject attributes on new elements. Generate
a canonical grid on output. Verify the generated package in a local office
reader before accepting the feature. Retain logical structure and text.
Visual formatting and exact ZIP bytes are outside scope.

Count ordinary and cell paragraphs together against 2,000 per document.
Keep aggregate 512 KiB UTF-8 including LF separators, 16,000 text fragments,
16,384 code points per paragraph, 40,000 XML elements, depth 8, 2 MiB ZIP,
2 MiB total decoded XML and 16 KiB per control part. Enforce all budgets
before large allocations and on generated outputs. The longest path
document/body/tbl/tr/tc/p/r/t fits depth 8.

## Protection and restoration

Use the existing explicit DOCX commands and Library API. Form one line
per paragraph or cell, in block order and row-major order inside a table.
The provider may receive only the operator-reviewed protected plain text.
The provider cannot infer row boundaries reliably. Keep documents, local
artifacts and layout on the device. Run detection and independent validation
on the complete projection, preserving per-paragraph boundaries. Refuse
cross-boundary substitutions and unresolved findings.

Use the existing signed 2.5 route for paragraph-only files, including old
archives. For table documents use signed DOCX revision 2.7
with the existing protected text digest and an ordered, bounded list of
paragraph markers and table dimensions. Encode `docx_layout` as a JSON
array containing `"p"` for a body paragraph or `[rows, columns]` for a
table with positive integer dimensions. Require at least one table in 2.7
and forbid this field on every other route. Store no source values in the list.
Reject unknown revisions, noncanonical descriptors, invalid counts,
missing or surplus lines and mixed route types. Use the existing signing
and local verification machinery unchanged.

For a text response require exact protected text, then derive cell positions
from the verified local layout. For a DOCX response require both exact
protected text and identical logical layout. Reject a flattened document
or a changed shape even if the lines match. Validate before manifest access.
Rebuild both local outputs from verified data and independently reparse each
to compare every block, row, cell and value before writing. Retain the
existing no-overwrite rule and fixed diagnostics.

## Refusals and follow-ups

Reject the whole file without export on any unsupported part, ambiguity,
incomplete validation or exceeded limit. Merged, nested or ragged tables,
multiple paragraphs per cell, styling, hidden text and links stay blocked.
Headers and footers require separate decisions on section references,
repeated content and reading order. Comments introduce other authors' text.
Tracked changes can retain deleted content. Fields can display derived or
external content. Embedded parts require separate parsers. Keep each blocked,
including unreferenced parts. Never silently discard them.

## Acceptance

- CLI and Library API. Exercise the original #721 split-run example and
  preserve the original price table as a before/after case. Add mixed
  paragraphs, multiple tables, empty cells, RU/EN and split email tokens.
  Check extraction, protected text, structural restoration and refusal separately.
- Exercise both restore inputs, old 2.5 fixtures, changed shapes with equal
  text, every unsupported feature and each exact limit and limit plus one.
  Assert source preservation and no new output on validation refusal.
- Compare generated files against independent expected facts and open them
  locally in LibreOffice. Run Linux and Windows checks under the project gates.
  Keep integrated installed-package tests and bilingual guides in #726–#727.
