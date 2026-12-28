# ADR-657. Verified local temporary storage for digital PDF intake

Accepted for [#657](https://github.com/MRDK80/allonym/issues/657). This
amends the digital PDF contract in [ADR-598](ADR-598-local-pdf-text.md)
by applying the temporary storage policy in [ADR-629](ADR-629-local-ocr-temp.md).

`prepare-pdf` and `PrivacyGateway.prepare_pdf` verify the temporary root
before reading the source, creating input temporary files, or starting the
PDF worker. They use the same OS classification and fail-closed handling of
`TMPDIR`, `TEMP`, `TMP`, and Python's cached temporary root as OCR. If the root
cannot be verified, the CLI exits with code 3 and the library raises
`DetectionError` with status `BLOCKED`. Both give a path-free diagnostic and
produce no new protected text or output artifacts.

The worker receives the verified root for its input file and private working
directory. Its temporary environment points to that private directory. The
Library API also uses the verified root for its default result workspace.
The existing path requirements for explicit inputs, CLI outputs, configuration,
and the Library API's explicit `workspace_dir` continue to apply.

The caller still reviews the full page and transcript locally. Confirmation
requires the same source snapshot, and cancellation stops before publication.
The operating-system classification and trusted-environment limits in ADR-629
apply equally to digital PDF intake.
