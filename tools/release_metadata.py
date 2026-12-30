"""Verify the README embedded in each release distribution without running it."""

from pathlib import Path

from tools.release_docs import read_doc, verify_readme
from tools.verify_package_build import (
    DIST_NAME,
    BuildGateError,
    header_values,
    public_metadata,
)


def verify_release_metadata(
    source: Path, sdist: Path, wheel: Path, version: str
) -> None:
    """Check the pair after release admission has bounded and verified the archives."""
    readme = read_doc(source / "README.md")
    verify_readme(readme, version)
    for message in public_metadata(sdist, wheel):
        # Expect one plain Markdown body, never an alternate or encoded description.
        if (
            message.defects
            or "Description" in message
            or "Content-Type" in message
            or "Content-Transfer-Encoding" in message
            or header_values(message, "Name") != (DIST_NAME,)
            or header_values(message, "Version") != (version,)
            or header_values(message, "Description-Content-Type") != ("text/markdown",)
        ):
            raise BuildGateError("invalid release description metadata")
        body = message.get_payload()
        if not isinstance(body, str) or body.rstrip("\n") != readme.rstrip("\n"):
            raise BuildGateError("release description differs from README")
