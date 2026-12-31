"""Модуль восстановления — Этап Э7 / Э8.

Публичный контракт:
    restore_text(
        llm_response: str,
        route_path: Path,
        manifest_path_override: Path | None,
        strict: bool,
    ) -> RestoreResult

Порядок проверок (ADR-434):
    1. Выбрать режим по доверенной конфигурации вызывающей стороны.
    2. В подписанном режиме проверить route.json.sig до разбора маршрута.
    3. Разрешить путь манифеста и проверить SHA-256 выбранного снимка.
    4. Получить Fernet-ключи и расшифровать записи проверенного снимка.
    5. Классифицировать токены и выполнить подстановки.

Классификация токенов:
    - Известный       — подставить значение во все вхождения.
    - Неизвестный     — строгий режим: RestoreStrictError (5); мягкий: предупреждение.
    - Искажённый      — строгий режим: RestoreStrictError (5); мягкий: предупреждение.
    - Пропавший       — всегда предупреждение, не ошибка (ADR-17).
    - Дублированный   — подстановка во все вхождения, счётчик в отчёт (ADR-18).

Отчёт (RestoreResult) содержит только счётчики и токены — без значений.

ADR-15: manifest_path разрешается относительно каталога route.json.
ADR-16: Строгий режим по умолчанию; мягкий — только по явному флагу --lenient.
ADR-17: Пропавший токен — предупреждение, не ошибка.
ADR-18: Дублированный токен — подстановка во все вхождения.
ADR-19: Чувствительность к регистру — токены регистрозависимы ([EMAIL_1] ≠ [email_1]).
ADR-21: Разведение кодов 3 и 5 — строгий токенный отказ → RestoreStrictError (5).
ADR-23: MultiFernet обеспечивает чтение манифестов, созданных до ротации.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from allonym.artifact_signing import (
    DOCX_ROUTE_VERSIONS,
    SIGNED_DOCX_TABLE_ROUTE_VERSION,
    SIGNED_ROUTE_VERSION,
    SIGNED_XLSX_SHEETS_ROUTE_VERSION,
    STRUCTURED_ROUTE_FORMATS,
    TABLE_ROUTE_DIGEST_FIELDS,
    XLSX_ROUTE_VERSIONS,
    ArtifactIntegrityError,
    read_signed_manifest,
    read_signed_route,
    signing_profile,
)
from allonym.crypto import DecryptionError, decrypt_multi
from allonym.docx_document import (
    MAX_DOCX_TEXT_BYTES,
    DocxError,
    docx_text_sha256,
    verified_docx_bytes,
)
from allonym.docx_xml import DocxLayout, DocxXmlError, read_docx_layout
from allonym.financial import FINANCIAL_TYPES
from allonym.input_parser import _DEFAULT_MAX_BYTES as _PLAIN_TEXT_BYTE_LIMIT
from allonym.json_document import (
    DocumentError,
    JsonValue,
    member_names,
)
from allonym.keystore import KeyNotFoundError, KeystoreError, get_all_keys
from allonym.manifest import decode_manifest
from allonym.models import (
    ConfigurationError,
    EntityType,
    InputError,
    ManifestEntry,
    RestoreStrictError,
)
from allonym.routing import LOC_ROUTE_FORMAT_VERSION, verify_manifest_integrity
from allonym.structured_document import (
    TABLE_FORMATS,
    StructuredFormat,
    parse_structured,
    serialize_structured,
)
from allonym.xlsx_document import (
    MAX_XLSX_TEXT_BYTES,
    XlsxError,
    is_multi_sheet_projection,
    parse_xlsx_projection,
    serialize_xlsx_projection,
    verified_xlsx_bytes,
    xlsx_projection_sha256,
)

_TOKEN_CANDIDATE_RE = re.compile(r"\[([^\[\]\n]+)\]")
_LOC_TOKEN_RE = re.compile(r"\[LOC_[1-9][0-9]*\]")
_VALID_TOKEN_RE = re.compile(r"^[A-Z][A-Z0-9]*_[1-9][0-9]*$")


@dataclass
class RestoreResult:
    """Результат восстановления — только счётчики и токены, без значений."""

    restored_text: str | None = field(default=None, repr=False)
    tokens_expected: set[str] = field(default_factory=set)
    tokens_found: set[str] = field(default_factory=set)
    tokens_missing: set[str] = field(default_factory=set)
    tokens_unknown: set[str] = field(default_factory=set)
    tokens_malformed: list[str] = field(default_factory=list)
    tokens_duplicated: set[str] = field(default_factory=set)
    warnings: list[str] = field(default_factory=list)
    strict: bool = True
    _structured_anomaly_counts: tuple[int, int] | None = field(default=None, repr=False)
    document_format: StructuredFormat | None = field(default=None, repr=False)
    docx_bytes: bytes | None = field(default=None, repr=False)
    xlsx_bytes: bytes | None = field(default=None, repr=False)

    @property
    def tokens_expected_count(self) -> int:
        return len(self.tokens_expected)

    @property
    def tokens_found_count(self) -> int:
        return len(self.tokens_found)

    @property
    def tokens_missing_count(self) -> int:
        return len(self.tokens_missing)

    @property
    def tokens_unknown_count(self) -> int:
        if self._structured_anomaly_counts is not None:
            return self._structured_anomaly_counts[0]
        return len(self.tokens_unknown)

    @property
    def tokens_malformed_count(self) -> int:
        if self._structured_anomaly_counts is not None:
            return self._structured_anomaly_counts[1]
        return len(self.tokens_malformed)


class RestoreError(Exception):
    """Ошибка восстановления: ошибка конфигурации / целостности → код 3 (ADR-21)."""


def _resolve_manifest_path(
    route_data: dict,  # type: ignore[type-arg]
    route_path: Path,
    manifest_path_override: Path | None,
) -> Path:
    """Разрешить путь к manifest.json (ADR-15)."""
    if manifest_path_override is not None:
        return manifest_path_override.resolve()

    raw = route_data.get("manifest_path")
    if not raw:
        raise ConfigurationError(
            "route.json is missing required field 'manifest_path'."
        )

    candidate = Path(raw)
    if candidate.is_absolute():
        return candidate
    return (route_path.parent / candidate).resolve()


def _classify_candidates(
    text: str,
    manifest_tokens: set[str],
) -> tuple[
    dict[str, list[tuple[int, int]]],
    set[str],
    list[str],
]:
    """Найти и классифицировать все кандидаты на токены в тексте."""
    known: dict[str, list[tuple[int, int]]] = {}
    unknown: set[str] = set()
    malformed: list[str] = []
    seen_malformed: set[str] = set()

    for m in _TOKEN_CANDIDATE_RE.finditer(text):
        inner = m.group(1)
        start, end = m.start(), m.end()

        if _VALID_TOKEN_RE.match(inner):
            if inner in manifest_tokens:
                known.setdefault(inner, []).append((start, end))
            else:
                unknown.add(inner)
        else:
            if inner not in seen_malformed:
                malformed.append(inner)
                seen_malformed.add(inner)

    return known, unknown, malformed


def _substitute(
    text: str,
    known: dict[str, list[tuple[int, int]]],
    value_map: dict[str, str],
) -> str:
    """Подставить значения для всех известных токенов (ADR-18)."""
    spans: list[tuple[int, int, str]] = []
    for token, positions in known.items():
        for start, end in positions:
            spans.append((start, end, token))
    spans.sort(key=lambda x: x[0], reverse=True)

    result = text
    for start, end, token in spans:
        result = result[:start] + value_map[token] + result[end:]
    return result


def _plain_response_size(text: str) -> int:
    if len(text) <= _PLAIN_TEXT_BYTE_LIMIT:
        try:
            size = len(text.encode("utf-8"))
        except UnicodeEncodeError:
            raise RestoreError("Invalid Unicode in the text response.") from None
        if size <= _PLAIN_TEXT_BYTE_LIMIT:
            return size
    raise RestoreError("Text response exceeds the byte limit.")


def _check_plain_result_size(
    response_bytes: int,
    known: dict[str, list[tuple[int, int]]],
    values: dict[str, str],
) -> None:
    size = response_bytes
    for token, occurrences in known.items():
        value = values[token]
        if len(value) > _PLAIN_TEXT_BYTE_LIMIT:
            raise RestoreError("Restored text exceeds the byte limit.")
        # Recognized tokens use ASCII and include two bracket bytes.
        size += len(occurrences) * (len(value.encode("utf-8")) - len(token) - 2)
    if size > _PLAIN_TEXT_BYTE_LIMIT:
        raise RestoreError("Restored text exceeds the byte limit.")


def _structured_token_candidates(text: str) -> Iterator[tuple[int, int, str]]:
    """Yield bracket candidates without treating an inner span as a token."""
    start = depth = 0
    for index, character in enumerate(text):
        if character == "[":
            if depth == 0:
                start = index
            depth += 1
        elif character == "]":
            if depth == 0:
                yield index, index + 1, "]"
                continue
            depth -= 1
            if depth == 0:
                yield start, index + 1, text[start + 1 : index]
    if depth:
        yield start, len(text), text[start:]


def _restore_structured_response(
    response: str,
    values: dict[str, str],
    result: RestoreResult,
    document_format: StructuredFormat,
    table: JsonValue = None,
) -> RestoreResult:
    label = document_format.upper()
    tabular = document_format in TABLE_FORMATS
    counts: Counter[str] = Counter()
    unknown: set[str] = set()
    malformed: set[str] = set()

    def substituted_parts(text: str) -> Iterator[str]:
        previous = 0
        for start, end, token in _structured_token_candidates(text):
            valid = _VALID_TOKEN_RE.fullmatch(token) is not None
            if valid and token in values:
                counts[token] += 1
                yield text[previous:start]
                yield values[token]
                previous = end
            elif result.strict or tabular:
                raise RestoreStrictError(
                    f"Strict mode: unacceptable token in a {label} value."
                )
            elif valid:
                unknown.add(token)
            else:
                malformed.add(token)
        yield text[previous:]

    try:
        document = (
            table
            if tabular
            else parse_structured(response, document_format)
        )
        if any(
            next(_structured_token_candidates(name), None) is not None
            for name in member_names(document)
        ):
            raise RestoreStrictError(f"Token candidate in a {label} member name.")
        result.restored_text = serialize_structured(
            document, substituted_parts, document_format
        )
        if tabular:
            parse_structured(result.restored_text, document_format)
    except DocumentError as exc:
        raise RestoreError(str(exc)) from None

    result.tokens_found = set(counts)
    result.tokens_missing = result.tokens_expected - result.tokens_found
    if tabular and result.tokens_missing:
        raise RestoreStrictError(f"{label} response is missing manifest tokens.")
    result.tokens_duplicated = {token for token, count in counts.items() if count > 1}
    result._structured_anomaly_counts = len(unknown), len(malformed)
    for token in sorted(result.tokens_missing):
        result.warnings.append(f"Token missing from LLM response: {token}")
    if unknown:
        result.warnings.append(f"Unknown tokens left unchanged in {label} values.")
    if malformed:
        result.warnings.append(
            f"Malformed candidates left unchanged in {label} values."
        )
    return result


def _load_manifest_multi_key(
    manifest_snapshot: bytes,
    keys: list[bytes],
) -> list[ManifestEntry]:
    """Загрузить манифест, перебирая ключи до первого успешного (ADR-23).

    Обеспечивает чтение манифестов, созданных до ротации, без ручных действий.
    """
    for key in keys:
        try:
            return decode_manifest(manifest_snapshot, key)
        except DecryptionError:
            continue
    raise ConfigurationError("Could not decrypt manifest with available keys.")


def restore_text(
    llm_response: str,
    route_path: Path,
    manifest_path_override: Path | None = None,
    strict: bool = True,
    *,
    signing_profile_dir: Path | None = None,
    legacy_unsigned: bool = False,
    response_had_bom: bool = False,
    response_format: StructuredFormat | None = None,
    local_docx: bool = False,
    response_layout: DocxLayout | None = None,
    local_xlsx: bool = False,
) -> RestoreResult:
    """Восстановить исходный текст, подставив значения токенов.

    Порядок проверок строго соблюдается (ADR-14, ADR-15).
    Расшифровка через MultiFernet (ADR-23): манифесты, созданные до
    ротации, остаются читаемы без ручных действий.
    """
    result = RestoreResult(strict=strict)

    table: JsonValue = None
    docx_layout: DocxLayout = ()
    if response_layout is not None and not local_docx:
        raise InputError("DOCX layout requires DOCX restoration.")
    xlsx_cells = None
    if local_xlsx and (local_docx or legacy_unsigned or response_format is not None):
        raise InputError("XLSX restore requires a signed XLSX route.")
    if legacy_unsigned and local_docx:
        raise InputError("DOCX restore requires a signed DOCX route.")
    if legacy_unsigned:
        try:
            route_data = json.loads(route_path.read_text(encoding="utf-8"))
            if not isinstance(route_data, dict) or route_data.get(
                "format_version"
            ) not in ("1.0", "1.1", LOC_ROUTE_FORMAT_VERSION):
                raise ValueError
            if "docx_layout" in route_data:
                raise ValueError
            manifest_path = _resolve_manifest_path(
                route_data, route_path, manifest_path_override
            )
            manifest_snapshot = manifest_path.read_bytes()
            verify_manifest_integrity(
                route_data, manifest_path, snapshot=manifest_snapshot
            )
        except ConfigurationError:
            raise ArtifactIntegrityError("Legacy integrity check failed.") from None
        except (ValueError, TypeError, RuntimeError, OSError):
            raise ConfigurationError(
                "Invalid or unavailable legacy artifact pair."
            ) from None
    else:
        keys_profile = signing_profile(signing_profile_dir, route_path.parent)
        route_data = read_signed_route(keys_profile, route_path)
        xlsx_route = route_data["format_version"] in XLSX_ROUTE_VERSIONS
        if xlsx_route != local_xlsx:
            raise InputError("Use XLSX restore with the matching signed XLSX route.")
        if local_xlsx:
            try:
                xlsx_cells = parse_xlsx_projection(llm_response)
                digest = xlsx_projection_sha256(xlsx_cells)
            except XlsxError as exc:
                raise RestoreError(str(exc)) from None
            multi_route = (
                route_data["format_version"] == SIGNED_XLSX_SHEETS_ROUTE_VERSION
            )
            if (
                response_had_bom
                or multi_route != is_multi_sheet_projection(xlsx_cells)
                or digest != route_data["xlsx_projection_sha256"]
            ):
                raise RestoreStrictError("XLSX response changed the signed cells.")
        docx_route = route_data["format_version"] in DOCX_ROUTE_VERSIONS
        if docx_route != local_docx or (local_docx and response_format is not None):
            raise InputError("Use DOCX restore with the matching signed DOCX route.")
        if local_docx:
            try:
                digest = docx_text_sha256(llm_response)
            except DocxError as exc:
                raise RestoreError(str(exc)) from None
            if response_had_bom or digest != route_data["docx_text_sha256"]:
                raise RestoreStrictError("DOCX response changed the signed paragraphs.")
            if route_data["format_version"] == SIGNED_DOCX_TABLE_ROUTE_VERSION:
                try:
                    docx_layout = read_docx_layout(
                        route_data["docx_layout"], llm_response.count("\n") + 1,
                    )
                except DocxXmlError:
                    raise ArtifactIntegrityError("Invalid DOCX layout.") from None
            # None is reserved for plain text. A paragraph-only DOCX supplies ().
            if response_layout is not None and response_layout != docx_layout:
                raise RestoreStrictError("DOCX response changed the signed layout.")
        signed_format = STRUCTURED_ROUTE_FORMATS.get(route_data["format_version"])
        if signed_format is not None and signed_format in TABLE_ROUTE_DIGEST_FIELDS:
            if response_format not in (None, signed_format):
                label = response_format.upper()
                raise InputError(
                    f"A {label} response file requires a signed {label} route."
                )
            label = signed_format.upper()
            if response_had_bom:
                raise RestoreError(
                    f"{label} response must not start with a byte order mark."
                )
            try:
                table = parse_structured(llm_response, signed_format)
                canonical = serialize_structured(
                    table, lambda text: (text,), signed_format
                )
            except DocumentError as exc:
                raise RestoreError(str(exc)) from None
            digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            if digest != route_data[TABLE_ROUTE_DIGEST_FIELDS[signed_format]]:
                raise RestoreStrictError(
                    f"{label} response changed the signed protected table."
                )
        try:
            manifest_path = _resolve_manifest_path(
                route_data, route_path, manifest_path_override
            )
        except (ValueError, RuntimeError, OSError):
            raise ArtifactIntegrityError("Invalid signed manifest path.") from None
        manifest_snapshot = read_signed_manifest(
            manifest_path, route_data.get("manifest_sha256")
        )

    route_version = route_data["format_version"]
    document_format = STRUCTURED_ROUTE_FORMATS.get(route_version)
    result.document_format = document_format
    if response_format is not None and response_format != document_format:
        label = response_format.upper()
        raise InputError(f"A {label} response file requires a signed {label} route.")
    if document_format and response_had_bom:
        raise RestoreError(
            f"{document_format.upper()} response must not start with a byte order mark."
        )

    # --- 4. Получить все ключи, загрузить манифест через MultiFernet (ADR-23) ---
    try:
        keys = get_all_keys()
    except KeyNotFoundError:
        raise KeyNotFoundError("Fernet key is missing.") from None
    except Exception:
        raise KeystoreError("Fernet keyring is unavailable.") from None

    # Перебираем все ключи до первого успешного (ADR-23).
    signed_route = (
        route_version in (
            SIGNED_ROUTE_VERSION, *DOCX_ROUTE_VERSIONS, *XLSX_ROUTE_VERSIONS,
        )
        or document_format is not None
    )
    loc_required = route_version == LOC_ROUTE_FORMAT_VERSION
    loc_allowed = loc_required or signed_route
    try:
        entries = _load_manifest_multi_key(manifest_snapshot, keys)
    except (ValueError, KeyError, TypeError, RecursionError):
        raise ArtifactIntegrityError("Invalid manifest record.") from None
    has_location = False
    financial_prefixes = frozenset(kind.value for kind in FINANCIAL_TYPES)
    for entry in entries:
        token_type = entry.token.removeprefix("[").partition("_")[0]
        if entry.entity_type in FINANCIAL_TYPES or token_type in financial_prefixes:
            if (
                not signed_route
                or token_type != entry.entity_type.value
                or not re.fullmatch(r"\[[A-Z]+_[1-9][0-9]*\]", entry.token)
            ):
                raise ArtifactIntegrityError("Invalid financial token in manifest.")
        is_location = entry.entity_type == EntityType.LOC
        has_location_token = entry.token.strip("[]").startswith("LOC_")
        if is_location or has_location_token:
            if not loc_allowed:
                raise ConfigurationError("LOC requires route format 1.2.")
            if not is_location or not _LOC_TOKEN_RE.fullmatch(entry.token):
                raise ConfigurationError("Invalid LOC token in manifest.")
            has_location = True
    if loc_required and not has_location:
        raise ConfigurationError("LOC route requires a LOC record.")

    # Строим словарь token -> plaintext через decrypt_multi (ADR-23)
    value_map: dict[str, str] = {}
    for entry in entries:
        token_key = entry.token.strip("[]")
        try:
            value_map[token_key] = decrypt_multi(entry.encrypted_value, keys)
        except DecryptionError:
            raise ArtifactIntegrityError("Could not decrypt manifest record.") from None

    manifest_tokens = set(value_map.keys())
    result.tokens_expected = set(manifest_tokens)
    if document_format is not None:
        return _restore_structured_response(
            llm_response, value_map, result, document_format, table
        )

    response_bytes = (
        0 if local_docx or local_xlsx else _plain_response_size(llm_response)
    )
    # Classify only cell values, never the JSON syntax of the projection.
    response_text = (
        "\n".join(value for _, value in xlsx_cells)
        if xlsx_cells is not None else llm_response
    )
    known, unknown, malformed = _classify_candidates(response_text, manifest_tokens)

    for token, positions in known.items():
        if len(positions) > 1:
            result.tokens_duplicated.add(token)

    result.tokens_found = set(known.keys())
    result.tokens_missing = manifest_tokens - result.tokens_found
    result.tokens_unknown = unknown
    result.tokens_malformed = malformed

    if xlsx_cells is not None:
        if unknown or malformed or result.tokens_missing:
            raise RestoreStrictError(
                "XLSX response does not match the manifest tokens."
            )
        restored = _restore_line_projection(
            response_text, known, value_map,
            label="XLSX", limit=MAX_XLSX_TEXT_BYTES + len(xlsx_cells) - 1,
        )
        try:
            values = restored.split("\n")
            result.restored_text = serialize_xlsx_projection([
                (address, value)
                for (address, _), value in zip(xlsx_cells, values, strict=True)
            ])
            result.xlsx_bytes = verified_xlsx_bytes(result.restored_text)
        except XlsxError as exc:
            raise RestoreError(str(exc)) from None
        return result

    if local_docx:
        if unknown or malformed or result.tokens_missing:
            raise RestoreStrictError(
                "DOCX response does not match the manifest tokens."
            )
        restored = _restore_line_projection(
            llm_response, known, value_map, label="DOCX", limit=MAX_DOCX_TEXT_BYTES,
        )
        try:
            result.docx_bytes = verified_docx_bytes(restored, docx_layout)
        except DocxError as exc:
            raise RestoreError(str(exc)) from None
        result.restored_text = restored
        return result

    for token in sorted(result.tokens_missing):
        result.warnings.append(f"Token missing from LLM response: {token}")

    if strict and (unknown or malformed):
        issues: list[str] = []
        if unknown:
            issues.append(f"Unknown tokens: {sorted(unknown)}")
        if malformed:
            issues.append(f"Malformed token candidates: {malformed}")
        raise RestoreStrictError(
            "Strict mode: the LLM response contains unacceptable tokens. "
            + "; ".join(issues)
        )

    if not strict:
        for token in sorted(unknown):
            result.warnings.append(f"Unknown token (left unchanged): [{token}]")
        for candidate in malformed:
            result.warnings.append(
                f"Malformed candidate (left unchanged): [{candidate}]"
            )

    _check_plain_result_size(response_bytes, known, value_map)
    restored = _substitute(llm_response, known, value_map)
    result.restored_text = restored
    return result


def _restore_line_projection(
    text: str, known: dict[str, list[tuple[int, int]]], values: dict[str, str],
    *, label: str, limit: int,
) -> str:
    boundary = "paragraph" if label == "DOCX" else "cell"
    size = len(text.encode("utf-8"))
    try:
        for token, occurrences in known.items():
            value = values[token]
            if "\n" in value:
                raise RestoreError(
                    f"A restoration value crosses a {label} {boundary} boundary."
                )
            if len(value) > limit:
                raise RestoreError(f"Restored {label} text exceeds the byte limit.")
            size += len(occurrences) * (len(value.encode("utf-8")) - len(token) - 2)
    except UnicodeError:
        raise RestoreError(f"Invalid Unicode in a {label} restoration value.") from None
    if size > limit:
        raise RestoreError(f"Restored {label} text exceeds the byte limit.")
    return _TOKEN_CANDIDATE_RE.sub(lambda match: values[match.group(1)], text)


def write_restored(
    text: str,
    out_path: Path,
    overwrite: bool = False,
) -> None:
    """Атомарно записать восстановленный текст в файл (ADR-12)."""
    if out_path.exists() and not overwrite:
        raise FileExistsError(
            f"File already exists: {out_path}. Use --overwrite to replace it."
        )

    # Подготовка каталога входит в ту же границу OSError, что и атомарная
    # запись (#36, ADR-33): отказ файловой системы на любом шаге даёт
    # ConfigurationError и код 3, не-OSError по-прежнему проходит наружу.
    #
    # Имя временного файла сохраняется до конца операции, а его удаление
    # выполняется в finally (#44, аудит #42): временный файл содержит
    # восстановленный plaintext, поэтому он не должен оставаться на диске
    # ни при одном неуспешном исходе, включая отказ os.replace.
    tmp_name: str | None = None
    published = False
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=out_path.parent, suffix=".tmp", prefix=".pgw_restore_"
        )
        try:
            stream = os.fdopen(fd, "w", encoding="utf-8", newline="")
        except BaseException:
            # fdopen не принял владение дескриптором — закрываем его сами,
            # иначе дескриптор утечёт до конца процесса.
            os.close(fd)
            raise
        with stream as fh:
            fh.write(text)
        # Дескриптор уже закрыт: на Windows unlink открытого файла невозможен.
        os.replace(tmp_name, out_path)
        published = True
    except OSError as exc:
        raise ConfigurationError(
            f"Could not write the result to {out_path}: {exc}"
        ) from exc
    finally:
        if tmp_name is not None and not published:
            try:
                os.unlink(tmp_name)
            except OSError:
                # Первичная ошибка записи важнее косметической уборки:
                # отказ самого unlink не маскирует и не подменяет её.
                pass
