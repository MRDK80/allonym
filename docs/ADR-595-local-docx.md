# ADR-595. Minimal local DOCX round trip

Status: accepted for implementation. Scope: [#595](https://github.com/MRDK80/allonym/issues/595).
This profile follows [ADR-525](ADR-525-format-expansion-evaluation.md)
and the existing [external trust boundary](SECURITY.md).
This decision defines the original paragraph profile. For rectangular
tables and signed route 2.7, see the extension in [ADR-722](ADR-722-docx-tables.md).

## Local workflow

Select DOCX explicitly. Prepare one local DOCX and independently
verify the protected text and a newly generated, editable DOCX before
publishing either result. The protected DOCX stays local. Use a trusted local filesystem for inputs
and outputs. An existing output path is never overwritten. Only the
operator-reviewed protected plain text may be sent to a provider.
Sources, restoration artifacts and restored output remain local.
Allonym does not start an office application or resolve links.

## Package and document profile

Accept ordinary single-disk ZIP with exactly these case-sensitive parts:

- `[Content_Types].xml` declares the standard relationship media type,
  the XML default, and the non-macro main document type for
  `/word/document.xml`.
- `_rels/.rels` contains one internal Transitional office document
  relationship to `word/document.xml`. Its identifier starts with an
  ASCII letter or underscore and has at most 32 ASCII identifier characters.
- `word/document.xml` contains one Transitional WordprocessingML main body.

Before XML parsing, verify the entire inventory, local and central
headers, sizes, CRCs and nonoverlapping coverage of the physical ZIP.
Accept stored or deflated parts with known lengths. Refuse encryption,
ZIP64, data descriptors, unsupported flags, duplicate or aliased names,
directory or link entries, comments, unknown extra fields and extraneous
bytes or parts, even unreferenced ones. Read parts into bounded memory
without filesystem extraction.

In the body, allow only `w:document`, one `w:body`, ordered `w:p`,
`w:r` and `w:t`. An empty paragraph is allowed and the document must
contain a non-whitespace character. Concatenate adjacent text nodes
within a paragraph without adding spaces. Preserve the exact decoded text
and ordered paragraphs, including empty paragraphs. Edge whitespace in a
text node requires explicit `xml:space="preserve"`. This is the only
permitted body attribute. Use UTF-8. Reject inline control and format
characters and line separators, unsupported elements and attributes,
DTD, user-defined entities, XInclude, processing instructions, XML
comments, CDATA and alternate content. Structural XML whitespace is allowed.

Reject tables, styles, hidden text, comments and revisions, fields,
links, headers, footers, footnotes, embedded objects, images, macros,
metadata parts and all other features outside the profile. Rebuild the
output package from its verified text projection and fixed XML and ZIP
metadata. Original package bytes, names and formatting are not preserved.

Each input or output may use at most 2 MiB of ZIP and 2 MiB of decompressed
XML, 16 KiB per control part, 512 KiB of UTF-8 paragraph projection,
2,000 paragraphs, 16,000 text fragments, 40,000 XML elements, 16,384 code
points per paragraph and XML depth 8. Enforce all limits on actual data.

## Protection and restoration

Use the existing detector and independent validator over the full
paragraph projection. Refuse a finding that cannot be safely protected,
including a replacement across a paragraph boundary. Validate that
substitutions preserve paragraph boundaries. Refuse unbound token delimiters. Independently reparse the
exact generated DOCX and compare all paragraph values to the verified
protected text before writing it. A validation failure returns no new
protected file. On a storage failure,
remove newly published files from this attempt where ownership can be
confirmed. The signed route is the completion marker. As for existing
preparation, a storage crash does not guarantee atomicity of the set.

Use dedicated signed DOCX route revision 2.5 binding the canonical protected paragraph
projection and existing local manifest. Require that same projection at
restore before reading the manifest. A minimal protected DOCX or its
equivalent plain text may supply that projection. Reject changed values
or ordering, incompatible DOCX features and wrong-format routes. Restore
only to a locally generated DOCX and reparse it before publication.
Opening an output in an office editor is supported within the profile.
Many editors add parts when saving, and such a saved document can be outside
this strict restore profile. Diagnostics use fixed, non-content messages.
