"""Read the documented release commands as data, without executing any of them."""

from __future__ import annotations

import re
from pathlib import Path

from tools.check_doc_languages import (
    DocLanguageError,
    read_document,
    without_comments,
    without_fences,
)
from tools.verify_installation_docs import LABELS, InstallationDocsError, extract_blocks

# Count unquoted and mixed-case requirements too. A second install can
# override a correct Source assignment without mentioning Source again.
_REQUIREMENT = re.compile(
    r"\ballonym(?:\[[^\]\r\n]+\])?[ \t]*(?:==|!=|~=|[<>]=?[ \t]*[0-9])", re.I
)


class ReleaseDocsError(ValueError):
    """Fixed diagnostics only. Source text and paths are untrusted."""


def read_doc(path: Path) -> str:
    """Read only regular, bounded UTF-8 files from the fixed release paths."""
    try:
        if path.is_symlink() or path.parent.is_symlink():
            raise ReleaseDocsError("release documentation symlink")
        return read_document(path)
    except (OSError, DocLanguageError):
        raise ReleaseDocsError("unreadable release documentation") from None


def _check_links(text: str, version: str) -> None:
    try:
        prose = without_comments(without_fences(text))
    except DocLanguageError:
        raise ReleaseDocsError("invalid release Markdown") from None
    links = re.findall(r"\[([^\[\]\n]+)\]\(([^)\s]+)\)", prose)
    for prefix, suffix in (
        ("https://pypi.org/project/allonym/", "/"),
        ("https://github.com/MRDK80/allonym/releases/tag/v", ""),
    ):
        matches = [(label, url) for label, url in links if url.startswith(prefix)]
        if len(matches) != 1:
            raise ReleaseDocsError("missing or ambiguous release link")
        label, url = matches[0]
        if url != prefix + version + suffix or re.findall(
            r"\d+\.\d+\.\d+[a-z0-9]*(?:\.(?:post|dev)\d+)*", label
        ) != [version]:
            raise ReleaseDocsError("stale release link or label")


def verify_readme(text: str, version: str) -> None:
    """Check the single pipx quick start used in source and distribution metadata."""
    _check_links(text, version)
    quick_start = text.partition("<!-- pgw-section: installation -->")[2]
    quick_start = quick_start.partition("<!-- pgw-section:")[0]
    commands = re.findall(r"^[ \t]*pipx[ \t]+install[ \t]+.+$", text, re.MULTILINE)
    if (
        len(commands) != 1
        or not commands[0].startswith("pipx install ")
        or "\n```bash\n" + commands[0] + "\n" not in quick_start
        or not commands[0].endswith(f' "allonym=={version}"')
        or len(_REQUIREMENT.findall(quick_start)) != 1
    ):
        raise ReleaseDocsError("invalid README installation command")


def _check_guide(text: str, version: str) -> None:
    # The maintenance walkthrough intentionally installs an older version first.
    _check_links(text.partition("<!-- pgw-section: maintenance -->")[0], version)
    try:
        blocks = extract_blocks(text)
    except InstallationDocsError:
        raise ReleaseDocsError("invalid installation blocks") from None
    if text.count("<!-- pgw-install-smoke:") != len(LABELS):
        raise ReleaseDocsError("ambiguous installation blocks")
    for name, body in blocks.items():
        if name.startswith("maintain-"):
            continue
        windows = name.endswith("-windows")
        pin = f"allonym=={version}"
        assignment = f"$Source = '{pin}'" if windows else f'Source="{pin}"'
        argument = "$Source" if windows else '"$Source"'
        # Match the documented templates, including the argument that consumes
        # Source. A matching pin in a comment or unused assignment proves nothing.
        if name.startswith("cli-"):
            command = (
                "& $PipxPython -m pipx install --python $Python"
                if windows
                else '"$PipxPython" -m pipx install --python "$Python"'
            )
        else:
            command = (
                "& $VenvPython -m pip install"
                if windows
                else ('"$VenvPython" -m pip install')
            )
        command += " --index-url https://pypi.org/simple " + argument
        lines = [line for line in body.splitlines() if "source" in line.lower()]
        if lines != [assignment, command] or len(_REQUIREMENT.findall(body)) != 1:
            raise ReleaseDocsError("invalid installation source or command")
    extras = text.partition("<!-- pgw-section: troubleshooting -->")[2]
    for extra in ("ocr", "pdf"):
        package = f"allonym[{extra}]"
        if extras.count(package) != 1 or f"`{package}=={version}`" not in extras:
            raise ReleaseDocsError("invalid optional dependency version")


def verify_release_docs(source: Path, version: str) -> None:
    """Compare both language pairs against the version from release admission."""
    if source.is_symlink():
        raise ReleaseDocsError("release documentation symlink")
    for suffix in (".md", ".ru.md"):
        verify_readme(read_doc(source / f"README{suffix}"), version)
        _check_guide(read_doc(source / "docs" / f"INSTALLATION{suffix}"), version)
