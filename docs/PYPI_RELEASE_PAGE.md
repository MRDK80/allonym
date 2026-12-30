# Package-page preparation (#126)

The [canonical English README](../README.md) is the single source of the package
long description (`project.readme = "README.md"`). This document is a verification
procedure, not a second marketing body or evidence that a release is published.

## Intended reader and limits

The README addresses individual users and small teams preparing text locally
before a manual external-LLM handoff. It describes both CLI and Library API,
actual Python support, optional extras and synthetic examples.
Pseudonymization is reversible; detector false negatives, keyring assumptions and
restored plaintext remain explicit before usage examples. Security guarantees
are defined by the [technical security model](SECURITY.md).

Root README links use the exact official GitHub `blob/main/` base so package-index
rendering does not depend on a repository-relative URL context. The bilingual
checker maps only that exact HTTPS repository/ref prefix to local targets while
retaining containment, private-file, symlink, encoding and anchor checks. It does
not establish remote availability or semantic translation equivalence. Other
paired guides retain directory-relative links.

[Allonym 0.8.0 Beta](https://pypi.org/project/allonym/0.8.0/) is published.
Keep the exact package version in README and INSTALLATION synchronized across
both languages. Release-facing link changes go through the project's approved
roadmap merge. A published PyPI page displays the description embedded in that
release's distribution metadata. The 0.8.0 description still shows the
previous 0.7.0 install command. Use `allonym==0.8.0` for this release.
Editing the repository README only affects future builds.

For the 0.8.1 Beta candidate, check that the README and both archive
descriptions show `allonym==0.8.1`. After publication, compare the command on
the versioned PyPI page with the one in the verified archives.

## Release checks

Before building a release, update the versioned PyPI and tag links, quick
start, Bash and PowerShell installation blocks, and OCR/PDF extras in both
languages. Keep the older version in the upgrade exercise. See the
[local preflight](RELEASE.md#проверка-документации-перед-выпуском).

The build smoke test selects pip for pipx and offers pip the local wheel. An unpublished
version can be installed with the documented commands. Check installation
from PyPI separately after publication. In both dry-run and publish modes,
Verify reads the candidate files as data. It requires the default installation
instructions to match the package version and both embedded descriptions
to match the English README before producing verified files.

## Artifact and rendering verification

Run the canonical build/metadata/install verifier from a clean candidate commit,
using a temporary root outside the checkout:

```bash
python tools/verify_package_build.py --temp-root /tmp/allonym-package-page-build
```

It builds sdist then wheel from that sdist and checks metadata, exact embedded
README, license, Python support, package contents, clean installs and applicable
synthetic installation/smoke flows. A successful build is not publication.

In a separate disposable validation environment install `twine` and
`readme-renderer[md]`, recording their exact resolved versions. Run only checks:

```bash
python -m twine check --strict /tmp/allonym-package-page-build/allonym-build-normal/dist/*
```

Extract the root PKG-INFO long description from sdist and METADATA long description
from wheel. Compare each byte-decoded body exactly with canonical README, render
both with `readme_renderer.markdown.render`, and inspect actual HTML. Check heading,
code/table/link output and that repository hrefs are absolute. Record artifact
hashes, source SHA, tool versions and results in the task delivery evidence.
Local HTML rendering is not an exact preview of every future PyPI UI/style change.

## Release boundary

[Trusted publishing](ADR-114-trusted-publishing.md), the
[release procedure](RELEASE.md) and [post-publication smoke plan](POST_PUBLICATION.md)
remain authoritative. Environment protection, exact source/tag/version, artifact
identity/digest and owner publication approval are still required. This task does
not dispatch publishing, create/move tags, create releases, change settings,
increment the version or upload anything to PyPI. The next Allonym version is a
separate release decision; license/dependency/support metadata remain subject
to the exact candidate checks.
