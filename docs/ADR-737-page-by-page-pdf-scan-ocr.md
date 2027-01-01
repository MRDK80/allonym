# ADR-737. Local page-by-page OCR for PDF scans

Accepted for [#737](https://github.com/MRDK80/allonym/issues/737) on 2027-01-01.
Roadmap baseline `a4df75ade9218ef6c340ab61c124b3f6909bd2e4`.
This extends the explicit scan input in [ADR-620](ADR-620-local-pdf-scan-ocr.md).
The local temporary storage policy in [ADR-629](ADR-629-local-ocr-temp.md)
still applies.

## Input and resources

Accept a single-revision, byte-canonical PDF 1.4 with a flat, ordered page
list and one classic xref table. Each page has one independent, opaque,
full-page baseline JPEG. Keep the existing one-page representation valid.
The same page objects repeat in order with unique content and JPEG streams.
Validate all object positions, references, stream boundaries and complete
file coverage before starting OCR. Reject mixed content, embedded text,
attachments, annotations and other objects outside this profile.

Verify local TEMP before reading the source. Copy at most 64 MiB of
compressed input into a private, delete-on-close snapshot in blocks of
1 MiB. Validate the structure and then read it page by page without
keeping every raster or building an index in memory. Keep the ADR-620
per-page limits, including 4096 pixels per side, 12 million pixels,
10 seconds for decoding and 15 seconds for recognition. There is no
fixed page count or document-wide timer.

Allow up to 128 MiB of OCR workspace files beyond the snapshot for the
active page. Count the managed decoder or OCR input and the model copies
before writing them. The pinned engine reads from stdin and emits TSV to
bounded stdout. Refuse an observed excess in its worker directory.
The total text budget is 512 KiB UTF-8 for the joined transcript and for
the protected prompt, in keeping with the existing signed text restore
limit. Keep the narrower per-page transcript limit.

## Review and output

Process one page at a time with the pinned local Tesseract and RU/EN models.
Require explicit confirmation of the complete raster and exact transcript of
each page, in order. Show page number and total in the CLI for multipage
input, and make those fields available on the Library API's multipage
review value. The existing callback still works with the same raster and
transcript fields. A single-page input still receives one `ImageReview`.

Recheck the verified TEMP directory identity before each page, before
recognition and at the end of review. Reread and compare the source to the
same snapshot before preparing protected
text. Join page transcripts with one blank line. Apply the existing local
detection, protection, independent validation and signed text restore.
Only the reviewed protected text is eligible for handoff.

Any unsupported content, uncertain OCR, invalid TEMP, resource failure,
timeout, source change or unconfirmed page blocks the entire document
before publication. Release temporary materials under the existing
cleanup policy. No partial export or cross-session resume is provided.

## Verification

Verify real Tesseract and Tk on Linux and Windows and exact CLI and Library
API round trips for one page, eight pages and a document of more than eight
pages. Include late cancellation, a changed source, a malformed final page,
an unverifiable TEMP and resource failures. Measure memory and snapshot and
worker storage separately. Use synthetic data for all acceptance evidence.
