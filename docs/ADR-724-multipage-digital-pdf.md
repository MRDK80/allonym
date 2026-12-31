# ADR-724. Multiple pages in the strict digital PDF profile

Accepted on 2026-12-31 for [issue #724](https://github.com/MRDK80/allonym/issues/724). Roadmap baseline
48ddd60bd6f9d6365c3274b5b444d2b5bd79bc63.

## Accepted input

Extend the narrow ADR-598 profile to one to eight digital pages. Keep
the existing one-page representation valid. Require a single revision
of classic PDF 1.4 with a flat page list. Page order comes from the
validated list. Require a unique page and content stream for every
entry. Validate every physical object, every reference and the complete
cross-reference table before handing the document to the local reader.
Allow only the existing page and text operations and one shared set of
the existing pinned embedded font and glyph mapping objects. Keep the
612 × 792 pt page, one RU/EN column and the existing line and spacing
rules. Each page has 1–40 lines, up to 72 allowed glyphs per line and
at most 16 KiB of content.

Keep the whole document at 10 MiB input, 128 KiB UTF-8 transcript,
8 MiB total PNG bytes and a 10-second worker limit. Keep the existing
1224 × 1584 preview for each page, with at most 15,510,528 pixels
across the document. Enforce page and aggregate limits independently.
Keep the verified local temporary storage requirement of ADR-657.

Additional fonts, columns, annotations, layers, forms, images, mixed
text and scans, and protected PDF generation are outside this increment.
Scans remain in the explicit local OCR workflow.

## Local review and output

An independent local reader must agree on page count, page order, line
geometry and exact transcript. Render each entire page. Confirm each
page in order using the existing CLI and Library API entry points.
Show the current page and page count. The API continues to accept the
same review callback signature, called once per page, with the page
number and total provided as metadata. A one-page review still calls
it once. All confirmations belong to the same snapshot. Before
protection, reread the source and verify it still matches that snapshot.

Join page transcripts with one blank line. The one-page text stays
byte-for-byte compatible. Protect the full text only after every page
is confirmed. Independently validate the text and all substitutions,
including preservation of line and page boundaries. Refuse a finding
that cannot be protected without crossing a boundary. Review the
protected text manually before sharing. Only that text can leave the
device. Restore through the existing signed text route.

Any unsupported content, reader mismatch, worker timeout, refusal,
review cancellation or source change blocks the entire document
without creating protected output. Avoid logging page content, file
paths and intermediate review material.

## Acceptance

Run CLI and Library API tests on Linux and Windows. Require an exact
RU/EN transcript and successful restoration for two pages and at the
eight-page boundary. Include the same text appearing on different pages.
Verify page order, separator preservation and independent PDFium
rendering. Check real Tk review on Windows, including cancellation
on a later page. Check old single-page input, excess pages, invalid
page ownership or order, unsupported objects, worker or review errors,
temporary storage refusal and source changes. Every refused document
must leave no new protected file or artifacts.

## Basis for the page limit

The synthetic sizing probe used the pinned PDFium and Pillow versions on
Linux and Windows. Eight dense pages took about one second and produced
5.54–5.67 MiB of PNGs. The sum of the two process peaks was up to 86 MiB.
Sixteen dense pages produced over 11 MiB of PNGs. Keep both the page
limit and the independent byte and time limits. Operator time and GUI
memory were outside those measurements.

A later stage will consider processing without a fixed page count by
staging per-page results locally under resource and batch time limits.
That stage requires a separate design.
