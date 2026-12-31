# ADR-723. Multiple text sheets in minimal local XLSX

Accepted on 2026-12-31 for [issue #723](https://github.com/MRDK80/allonym/issues/723). Roadmap baseline
23a194840bc2e76cb8ad8eba96f2ba24aa93be68.

The current ADR-599 profile reads one visible Sheet1. It already resolves
plain shared strings and distinguishes an absent cell, an explicit empty
string and a string with leading zeros.

## Accepted first increment

Accept up to eight visible text sheets with the canonical names Sheet1
through Sheet8 in workbook order. Require contiguous names from Sheet1.
One Sheet1 retains its existing profile and route 2.6. Canonical names make
the first increment usable without sending identifiers from sheet titles.
Decide custom sheet names separately, including how to restore a sensitive
title locally. Defer numeric, boolean and date cells until their treatment
by detection and exact restoration is agreed.

Enumerate and verify the full ZIP and XML inventory. Require each declared
sheet to map one-to-one to its canonical internal worksheet part. Reject
extra or repeated parts and targets. Every listed sheet must contain at
least one explicit text cell. Retain all existing restrictions on text,
ordering, control characters, formula-like strings and local paths.

Support the existing plain inline and shared string forms. If a global
shared string table is present, validate indices, counts and referenced
items across all sheets under the current plain-string restrictions. Keep
the ADR-599 limit of 2 MiB ZIP and 2 MiB XML, 16 KiB per control part,
40,000 XML elements, 512 KiB decoded text, 8,192 cells and 1 MiB JSON
across the entire workbook. Keep 2,000 rows, 64 columns and 4,096 code
points per cell under the existing address and value rules.

## Projection and restoration

Use the existing explicit XLSX CLI and Library API. Use a separate
signed XLSX route revision 2.8 for multiple sheets. Bind the canonical
protected JSON to the route with the existing integrity mechanism. Identify
each cell by sheet ordinal and canonical address. Route 2.8 uses an
ordered array of records in the form `[sheet, address, text]`. Sheet numbers
are integers starting at 1. Route 2.6 retains the existing two-string
records for a single Sheet1. Both versions use canonical JSON. Preserve sheet order,
cell coordinates, exact strings, sparse cells and explicit empty values.
Only the reviewed protected JSON may be shared. The workbook, route,
manifest and restored result stay local.

Validate every cell and its coordinates and check the whole protected
projection independently. Independently reparse the exact generated
workbook before writing, including a reconstruction check for the original
layout and values. Reject any missing, repeated, changed or reordered
sheet or cell before manifest access on restore. Refuse the entire workbook
without export on any incomplete check.

Hidden sheets, rows and columns, formulas and their caches, comments,
external links, styles, merged cells, embedded parts and other unapproved
features are outside this first increment.

## Acceptance

Check the existing profile and old 2.6 restoration. Use independent
synthetic expectations for the order of sheets and the distinction between
Sheet1!A1 and Sheet2!A1. Include leading zeros, explicit empty and absent
cells, shared string reuse across sheets, swaps, unsupported parts, and
each global limit at and just beyond the boundary. Compare CLI and Library
API outcomes and open the protected and restored workbooks in LibreOffice
Calc. Verify on Linux and Windows.
