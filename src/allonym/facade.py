"""Allonym library facade and stable public models.

PrivacyGateway provides prepare -> external processing -> restore, followed by
explicit discard. Only protected text is intended for the external consumer.
Context is opaque and serializable through to_token/from_token; it contains
references, format version and authentication code, not plaintext, keys,
ciphertext or manifest contents. It survives process restart while protected
artifacts remain and the required key is available. Restore is repeatable and
does not modify artifacts. The consumer releases resources explicitly with
discard; delayed external responses preclude automatic deletion. There is no
facade context-manager API. Each prepare gets an isolated workspace. Public
model repr/str exclude text, values and protected context contents.
"""

from __future__ import annotations

import base64
import json
import secrets
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from allonym import context_trust as _trust
from allonym import keystore as _keystore
from allonym import pipeline as _pipeline
from allonym import restore as _restore
from allonym import routing as _routing
from allonym.artifact_signing import signing_profile
from allonym.config_yaml import ConfigLoadError
from allonym.docx_document import (
    DocxError,
    is_local_docx_output,
    read_docx,
    verified_docx_bytes,
)
from allonym.docx_xml import DocxLayout
from allonym.exceptions import (
    ConfigurationError,
    DetectionError,
    IntegrityError,
    KeyStoreError,
    RestoreError,
    StrictTokenError,
)
from allonym.image_intake import ImageFormat, ImageInputError
from allonym.image_ocr import ImageOCRConfig, ImageReview, review_image
from allonym.json_document import DocumentError
from allonym.local_document import is_local_document_path
from allonym.local_ocr_temp import OCRTempError, require_local_ocr_temp
from allonym.models import ConfigurationError as _InternalConfigurationError
from allonym.models import InputError as _InternalInputError
from allonym.models import ProcessingStatus as _ProcessingStatus
from allonym.models import RestoreStrictError as _InternalStrictError
from allonym.pdf_review import PdfReview
from allonym.signing_keys import SigningRegistryError
from allonym.structured_document import (
    CheckedYamlSource,
    DocumentFormat,
    preflight_source,
)
from allonym.xlsx_document import (
    XlsxError,
    is_local_xlsx_output,
    is_local_xlsx_path,
    read_xlsx_projection,
    verified_xlsx_bytes,
)

__all__ = [
    "CONTEXT_FORMAT_VERSION",
    "GatewayConfig",
    "PreparedPayload",
    "PrivacyGateway",
    "RestoreContext",
    "RestoredPayload",
]

CONTEXT_FORMAT_VERSION = "2"

# Права рабочего каталога: только владелец.
_WORKSPACE_MODE = 0o700

# Нейтральная метка источника для библиотечных операций.
_SOURCE_REF = "library"


@dataclass(frozen=True, slots=True)
class GatewayConfig:
    """Immutable library configuration.

    routing_config_path: Optional routing YAML; None uses safe library defaults.
    entities_config_path: Optional detector configuration; None uses project defaults.
    workspace_dir: Optional artifact base; None creates an owned temporary directory.
    strict: Strict fail-closed restoration, disabled only by explicit consumer choice.
    keep_artifacts: Preserve artifacts when releasing context; removal is the
        consumer's responsibility.
    signing_profile_dir: Operator-selected local profile outside the artifacts.
    """

    routing_config_path: Path | None = None
    entities_config_path: Path | None = None
    workspace_dir: Path | None = None
    strict: bool = True
    keep_artifacts: bool = False
    signing_profile_dir: Path | None = None


@dataclass(frozen=True, slots=True)
class RestoreContext:
    """Opaque restoration context, passed back to restore without interpretation.

    No public data fields expose plaintext, keys, ciphertext, manifest contents or
    internal detector/tokenizer structures. Serialized context is authenticated
    (ADR-34); token fields alone never grant workspace-deletion authority.
    """

    _handle: str
    _route_path: Path
    _workspace_dir: Path
    _base_dir: Path
    _owned_workspace: bool = False
    _correlation_id: str | None = None
    _signature: str | None = None

    def __repr__(self) -> str:
        """Return a representation without protected text or context contents."""
        return "RestoreContext(<opaque>)"

    def __str__(self) -> str:
        """Return a representation without protected text or context contents."""
        return self.__repr__()

    def _payload(self) -> dict[str, object]:
        """Вернуть подписываемую полезную нагрузку контекста."""
        return {
            "v": CONTEXT_FORMAT_VERSION,
            "handle": self._handle,
            "route": str(self._route_path),
            "workspace": str(self._workspace_dir),
            "base": str(self._base_dir),
            "owned": self._owned_workspace,
            "correlation_id": self._correlation_id,
        }

    def to_token(self) -> str:
        """Serialize context for transfer between local processes.

        The token contains references, format version and an authentication code, not
        key material. Protect access as carefully as access to the artifacts.
        """
        payload: dict[str, object] = dict(self._payload())
        payload["sig"] = self._signature
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii")

    @classmethod
    def from_token(cls, token: str) -> RestoreContext:
        """Parse a token produced by to_token.

        Structural parsing carries the authentication code into the object; it is
        verified immediately before an operation relying on it. Version 1 tokens are
        unsupported (ADR-34).

        Raises:
            RestoreError: Malformed/incomplete token, missing authentication code or
                unsupported format version.
        """
        try:
            raw = base64.urlsafe_b64decode(token.encode("ascii"))
            decoded: object = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise RestoreError(
                "Недействительный контекст восстановления."
            ) from exc

        if not isinstance(decoded, dict):
            raise RestoreError("Недействительный контекст восстановления.")
        if decoded.get("v") != CONTEXT_FORMAT_VERSION:
            raise RestoreError(
                "Неподдерживаемая версия контекста восстановления."
            )

        signature = decoded.get("sig")
        if not isinstance(signature, str) or not signature:
            raise RestoreError("Контекст восстановления неполон.")

        try:
            correlation_raw = decoded["correlation_id"]
            return cls(
                _handle=str(decoded["handle"]),
                _route_path=Path(str(decoded["route"])),
                _workspace_dir=Path(str(decoded["workspace"])),
                _base_dir=Path(str(decoded["base"])),
                _owned_workspace=bool(decoded["owned"]),
                _correlation_id=(
                    None if correlation_raw is None else str(correlation_raw)
                ),
                _signature=signature,
            )
        except KeyError as exc:
            raise RestoreError("Контекст восстановления неполон.") from exc


@dataclass(frozen=True, slots=True)
class PreparedPayload:
    """Preparation result for external processing.

    text: Protected text; detection limits still apply.
    context: Opaque restoration context; keep local.
    correlation_id: Consumer-supplied identifier; do not place sensitive data here.
    token_count: Number of substituted tokens; names are not exposed by this model.
    Send only the intended text, never the whole payload, to an external consumer.
    """

    text: str
    context: RestoreContext
    correlation_id: str | None = None
    token_count: int = 0

    def __repr__(self) -> str:
        """Return a representation without protected text or context contents."""
        return (
            "PreparedPayload("
            f"text_length={len(self.text)}, "
            f"token_count={self.token_count}, "
            f"has_correlation_id={self.correlation_id is not None}, "
            "context=<opaque>)"
        )

    def __str__(self) -> str:
        """Return a representation without protected text or context contents."""
        return self.__repr__()


@dataclass(frozen=True, slots=True)
class RestoredPayload:
    """Restoration result after external processing.

    text: Restored plaintext with source values; protect it like the original.
    correlation_id: Consumer-supplied operation identifier.
    tokens_restored: Number of restored tokens.
    tokens_missing: Tokens absent from the response, not an error by itself.
    """

    text: str
    correlation_id: str | None = None
    tokens_restored: int = 0
    tokens_missing: int = 0

    def __repr__(self) -> str:
        """Return a representation without protected text or context contents."""
        return (
            "RestoredPayload("
            f"text_length={len(self.text)}, "
            f"tokens_restored={self.tokens_restored}, "
            f"tokens_missing={self.tokens_missing}, "
            f"has_correlation_id={self.correlation_id is not None})"
        )

    def __str__(self) -> str:
        """Return a representation without protected text or context contents."""
        return self.__repr__()


class PrivacyGateway:
    """Public library facade for Allonym.

    No mutable operation state is retained across calls. Routing configuration is
    loaded per call, keys are requested per operation, and each preparation gets
    its own workspace. One instance may be used by multiple threads. It does not
    log text, source values, keys or protected-artifact contents.
    """

    def __init__(self, config: GatewayConfig | None = None) -> None:
        """Create the facade with the selected configuration."""
        self._config = config if config is not None else GatewayConfig()

    @property
    def config(self) -> GatewayConfig:
        """Return the facade configuration."""
        return self._config

    def prepare_image(
        self,
        path: Path,
        *,
        ocr: ImageOCRConfig,
        review: Callable[[ImageReview], bool],
        declared_format: ImageFormat | None = None,
        correlation_id: str | None = None,
    ) -> PreparedPayload:
        """Review one local image transcript, then apply existing text protection.

        The trusted local reviewer must compare the complete normalized image
        and transcript before returning True. Review the protected result again
        before handing it to an external consumer.
        """
        try:
            text = review_image(path, ocr, review, declared_format=declared_format)
            temp_root = require_local_ocr_temp()
        except (ImageInputError, OCRTempError) as exc:
            raise DetectionError(str(exc), status="BLOCKED") from None
        try:
            return self._prepare(text, "text", correlation_id, temp_root=temp_root)
        except DetectionError as exc:
            raise DetectionError(
                "Image transcript preparation was refused.", status=exc.status,
            ) from None
        except ConfigurationError:
            raise ConfigurationError(
                "Image preparation configuration failed."
            ) from None
        except KeyStoreError:
            raise KeyStoreError(
                "Image preparation could not access its keys."
            ) from None

    def prepare_pdf(
        self,
        path: Path,
        *,
        review: Callable[[PdfReview], bool],
        correlation_id: str | None = None,
    ) -> PreparedPayload:
        """Review every page of a local digital PDF, then prepare protected text.

        The trusted reviewer compares each complete rendered page and transcript.
        Review the protected result again before external handoff.
        """
        from allonym.pdf_review import PdfInputError, review_pdf

        paths = (
            path,
            self._config.routing_config_path,
            self._config.entities_config_path,
            self._config.workspace_dir,
            self._config.signing_profile_dir,
        )
        if any(
            value is not None and not is_local_document_path(value) for value in paths
        ):
            raise ConfigurationError("PDF preparation requires local paths.")
        try:
            text, temp_root = review_pdf(path, review)
        except PdfInputError as exc:
            raise DetectionError(str(exc), status="BLOCKED") from None
        try:
            return self._prepare(
                text, "text", correlation_id, local_pdf=True, temp_root=temp_root,
            )
        except DetectionError as exc:
            raise DetectionError(
                "PDF transcript preparation was refused.", status=exc.status,
            ) from None
        except ConfigurationError:
            raise ConfigurationError("PDF preparation configuration failed.") from None
        except KeyStoreError:
            raise KeyStoreError("PDF preparation could not access its keys.") from None

    def prepare_pdf_scan(
        self,
        path: Path,
        *,
        config: ImageOCRConfig,
        review: Callable[[ImageReview], bool],
        correlation_id: str | None = None,
    ) -> PreparedPayload:
        """Review a local PDF scan with pinned OCR, then prepare protected text.

        For every page, compare the complete raster and transcript before returning
        literal True from the trusted local reviewer. Review the protected result
        before handoff.
        """
        from allonym.pdf_scan_ocr import (
            PdfScanInputError,
            is_local_scan_path,
            review_pdf_scan,
        )

        if not isinstance(config, ImageOCRConfig):
            raise ConfigurationError("Invalid local PDF scan OCR configuration.")
        paths = (
            path,
            config.executable,
            config.tessdata,
            self._config.routing_config_path,
            self._config.entities_config_path,
            self._config.workspace_dir,
            self._config.signing_profile_dir,
        )
        if any(
            value is not None and not is_local_scan_path(value) for value in paths
        ):
            raise ConfigurationError("PDF scan preparation requires local paths.")
        try:
            text = review_pdf_scan(path, config, review)
            temp_root = require_local_ocr_temp()
        except (PdfScanInputError, OCRTempError) as exc:
            raise DetectionError(str(exc), status="BLOCKED") from None
        try:
            return self._prepare(
                text, "text", correlation_id,
                local_pdf_scan=True, temp_root=temp_root,
            )
        except DetectionError as exc:
            raise DetectionError(
                "PDF scan transcript preparation was refused.", status=exc.status,
            ) from None
        except ConfigurationError:
            raise ConfigurationError(
                "PDF scan preparation configuration failed."
            ) from None
        except KeyStoreError:
            raise KeyStoreError("PDF scan could not access its keys.") from None

    def prepare(
        self,
        text: str,
        *,
        correlation_id: str | None = None,
        input_format: DocumentFormat = "text",
    ) -> PreparedPayload:
        """Prepare text for external processing.

        Args:
            text: Consumer input text.
            correlation_id: Optional non-sensitive identifier returned to the caller.
            input_format: Explicit format. Structured input requires one document.

        Returns:
            PreparedPayload with protected text and an opaque local context.

        Raises:
            ConfigurationError: Invalid configuration or unavailable workspace.
            KeyStoreError: Key unavailable in the key store.
            DetectionError: Fail-closed preparation; no protected payload is returned.
                Failure cleanup follows the documented artifact-cleanup guarantees.
        """
        if input_format not in ("text", "json", "yaml", "csv", "tsv"):
            raise ConfigurationError("Unsupported input format.")
        try:
            checked = preflight_source(text, input_format)
        except DocumentError as exc:
            raise DetectionError(f"Invalid {input_format.upper()} input.") from exc
        try:
            return self._prepare(
                text, input_format, correlation_id, checked_yaml=checked,
            )
        finally:
            if checked is not None:
                checked.discard()

    def prepare_docx(
        self,
        path: Path,
        *,
        output_path: Path,
        correlation_id: str | None = None,
    ) -> PreparedPayload:
        """Create a protected local DOCX and return protected plain text for review."""
        if not is_local_docx_output(output_path):
            raise ConfigurationError("DOCX output requires a .docx file path.")
        try:
            text, layout = read_docx(path)
        except DocxError as exc:
            raise DetectionError(str(exc), status="BLOCKED") from None
        try:
            prepared = self._prepare(
                text, "text", correlation_id, local_docx=True, docx_layout=layout,
            )
        except DetectionError as exc:
            raise DetectionError(
                "DOCX preparation was refused.", status=exc.status
            ) from None
        except ConfigurationError:
            raise ConfigurationError("DOCX preparation configuration failed.") from None
        except KeyStoreError:
            raise KeyStoreError("DOCX preparation could not access its keys.") from None
        try:
            _pipeline._write_atomic(
                output_path, verified_docx_bytes(prepared.text, layout), overwrite=False
            )
        except (OSError, DocxError):
            self.discard(prepared.context)
            raise ConfigurationError("Could not create the protected DOCX.") from None
        return prepared

    def prepare_xlsx(
        self,
        path: Path,
        *,
        output_path: Path,
        correlation_id: str | None = None,
    ) -> PreparedPayload:
        """Create a protected local XLSX and return protected JSON for review."""
        if not is_local_xlsx_output(output_path):
            raise ConfigurationError("XLSX output requires a local .xlsx file path.")
        paths = (
            self._config.routing_config_path,
            self._config.entities_config_path,
            self._config.workspace_dir,
            self._config.signing_profile_dir,
        )
        if any(path is not None and not is_local_xlsx_path(path) for path in paths):
            raise ConfigurationError("XLSX preparation requires local paths.")
        try:
            projection = read_xlsx_projection(path)
        except XlsxError:
            raise DetectionError(
                "Invalid local XLSX input.", status="BLOCKED",
            ) from None
        try:
            return self._prepare(
                projection, "text", correlation_id, xlsx_output=output_path,
            )
        except DetectionError as exc:
            raise DetectionError(
                "XLSX preparation was refused.", status=exc.status
            ) from None
        except ConfigurationError:
            raise ConfigurationError("XLSX preparation configuration failed.") from None
        except KeyStoreError:
            raise KeyStoreError("XLSX preparation could not access its keys.") from None

    def _prepare(
        self,
        text: str,
        input_format: DocumentFormat,
        correlation_id: str | None,
        *,
        checked_yaml: CheckedYamlSource | None = None,
        local_docx: bool = False,
        docx_layout: DocxLayout = (),
        xlsx_output: Path | None = None,
        local_pdf: bool = False,
        local_pdf_scan: bool = False,
        temp_root: Path | None = None,
    ) -> PreparedPayload:
        routing_cfg = self._load_routing()
        handle = secrets.token_hex(16)
        workspace = self._create_workspace(handle, temp_root=temp_root)

        try:
            signing_profile(self._config.signing_profile_dir, workspace)
            try:
                key = _keystore.get_key()
            except _keystore.KeystoreError:
                raise
            except Exception:
                # Native keyring plugins may include sensitive details in errors.
                raise _keystore.KeystoreError("Key store is unavailable.") from None
            except BaseException:
                # A cancelled key request cannot return a context for cleanup.
                if checked_yaml is not None:
                    self._remove_workspace(workspace)
                raise
            result = _pipeline.prepare_pipeline(
                text=text,
                source_ref=_SOURCE_REF,
                routing_cfg=routing_cfg,
                key=key,
                out_dir=workspace,
                overwrite=False,
                signing_profile_dir=self._config.signing_profile_dir,
                entities_config_path=self._config.entities_config_path,
                document_format=input_format,
                checked_yaml=checked_yaml,
                local_docx=local_docx,
                docx_layout=docx_layout,
                local_xlsx=xlsx_output is not None,
                local_pdf=local_pdf,
                local_pdf_scan=local_pdf_scan,
            )
        except SigningRegistryError as exc:
            self._remove_workspace(workspace)
            raise ConfigurationError("Invalid or unavailable signing profile.") from exc
        except _keystore.KeystoreError as exc:
            self._remove_workspace(workspace)
            raise KeyStoreError("Key is unavailable.") from exc
        except _InternalInputError as exc:
            self._remove_workspace(workspace)
            raise DetectionError(f"Invalid {input_format.upper()} input.") from exc
        except _InternalConfigurationError as exc:
            self._remove_workspace(workspace)
            message = (
                exc.public_message if isinstance(exc, ConfigLoadError)
                else "Подготовка невозможна: некорректная конфигурация."
            )
            raise ConfigurationError(message) from exc
        except OSError as exc:
            self._remove_workspace(workspace)
            raise ConfigurationError(
                "Не удалось записать защищённые артефакты."
            ) from exc

        if result.status is not _ProcessingStatus.OK:
            self._remove_workspace(workspace)
            raise DetectionError(
                "Подготовка остановлена: текст не признан безопасным.",
                status=str(result.status.value),
            )

        prompt_path = result.prompt_path
        route_path = result.route_path
        if prompt_path is None or route_path is None:
            self._remove_workspace(workspace)
            raise ConfigurationError(
                "Подготовка не сформировала защищённые артефакты."
            )

        try:
            protected_text = prompt_path.read_bytes().decode("utf-8")
            token_count = result.token_count
        except (OSError, ValueError) as exc:
            self._remove_workspace(workspace)
            raise ConfigurationError(
                "Не удалось прочитать защищённые артефакты."
            ) from exc

        configured_base = self._config.workspace_dir
        base_dir = _trust.resolve_trusted_base(
            configured_base if configured_base is not None else temp_root
        )
        workspace_secret = _trust.new_workspace_secret()
        try:
            _trust.write_owner_marker(workspace, handle, workspace_secret)
        except OSError as exc:
            self._remove_workspace(workspace)
            raise ConfigurationError(
                "Не удалось закрепить владение рабочим каталогом."
            ) from exc

        unsigned = RestoreContext(
            _handle=handle,
            _route_path=route_path,
            _workspace_dir=workspace,
            _base_dir=base_dir,
            _owned_workspace=True,
            _correlation_id=correlation_id,
        )
        context = RestoreContext(
            _handle=handle,
            _route_path=route_path,
            _workspace_dir=workspace,
            _base_dir=base_dir,
            _owned_workspace=True,
            _correlation_id=correlation_id,
            _signature=_trust.sign_payload(
                unsigned._payload(), workspace_secret
            ),
        )
        if xlsx_output is not None:
            try:
                _pipeline._write_atomic(
                    xlsx_output, verified_xlsx_bytes(protected_text), overwrite=False,
                )
            except (OSError, XlsxError):
                self._remove_workspace(workspace)
                raise ConfigurationError(
                    "Could not create the protected XLSX.",
                ) from None
        return PreparedPayload(
            text=protected_text,
            context=context,
            correlation_id=correlation_id,
            token_count=token_count,
        )

    def restore(
        self,
        text: str,
        *,
        context: RestoreContext,
        correlation_id: str | None = None,
        legacy_unsigned: bool = False,
    ) -> RestoredPayload:
        """Restore source values in an external response.

        Artifact integrity is checked before plaintext is returned. In strict mode,
        invalid response tokens cause rejection rather than returning plaintext.

        Args:
            text: Untrusted external response.
            context: Opaque context returned by prepare.
            legacy_unsigned: Explicitly restore a trusted legacy 1.x archive.
            correlation_id: Optional identifier, defaulting to the context's value.

        Returns:
            RestoredPayload containing sensitive plaintext and token counts.

        Raises:
            ConfigurationError: Missing or invalid trusted profile or restore mode.
            RestoreError: Invalid context or restoration cannot complete.
            StrictTokenError: Unknown or malformed response token in strict mode.
            IntegrityError: Artifact validation failed; no plaintext returned.
            KeyStoreError: Key unavailable in the key store.
        """
        return self._restore_response(
            text, context, correlation_id, legacy_unsigned=legacy_unsigned
        )

    def restore_docx(
        self,
        response: str | Path,
        *,
        context: RestoreContext,
        output_path: Path,
        correlation_id: str | None = None,
    ) -> RestoredPayload:
        """Restore an unchanged DOCX or protected text projection to a local DOCX."""
        if not is_local_docx_output(output_path):
            raise ConfigurationError("DOCX output requires a .docx file path.")
        try:
            text, layout = (
                read_docx(response) if isinstance(response, Path) else (response, None)
            )
        except DocxError:
            raise RestoreError("Invalid DOCX response.") from None
        return self._restore_response(
            text, context, correlation_id, docx_output=output_path,
            response_layout=layout,
        )

    def restore_xlsx(
        self,
        response: str | Path,
        *,
        context: RestoreContext,
        output_path: Path,
        correlation_id: str | None = None,
    ) -> RestoredPayload:
        """Restore an unchanged minimal XLSX or protected JSON to a local XLSX."""
        if not is_local_xlsx_output(output_path):
            raise ConfigurationError("XLSX output requires a local .xlsx file path.")
        profile_dir = self._config.signing_profile_dir
        if not is_local_xlsx_path(context._route_path) or (
            profile_dir is not None and not is_local_xlsx_path(profile_dir)
        ):
            raise ConfigurationError("XLSX restoration requires local paths.")
        try:
            projection = (
                read_xlsx_projection(response)
                if isinstance(response, Path)
                else response
            )
        except XlsxError:
            raise RestoreError("Invalid XLSX response.") from None
        try:
            return self._restore_response(
                projection, context, correlation_id, xlsx_output=output_path
            )
        except (ConfigurationError, IntegrityError, KeyStoreError, RestoreError) as exc:
            raise exc from None

    def _restore_response(
        self,
        text: str,
        context: RestoreContext,
        correlation_id: str | None,
        *,
        legacy_unsigned: bool = False,
        docx_output: Path | None = None,
        response_layout: DocxLayout | None = None,
        xlsx_output: Path | None = None,
    ) -> RestoredPayload:
        if not isinstance(legacy_unsigned, bool):
            raise ConfigurationError("Invalid archive mode.")
        if not legacy_unsigned and self._config.signing_profile_dir is None:
            raise ConfigurationError("A signing profile is required.")
        effective_id = (
            correlation_id
            if correlation_id is not None
            else context._correlation_id
        )
        route_path = context._route_path
        if not route_path.is_file():
            raise RestoreError("Контекст восстановления недействителен.")

        try:
            result = _restore.restore_text(
                llm_response=text,
                route_path=route_path,
                manifest_path_override=None,
                strict=self._config.strict,
                signing_profile_dir=self._config.signing_profile_dir,
                legacy_unsigned=legacy_unsigned,
                local_docx=docx_output is not None,
                response_layout=response_layout,
                local_xlsx=xlsx_output is not None,
            )
        except _InternalStrictError as exc:
            raise StrictTokenError(
                "Строгий режим: внешний ответ содержит недопустимые токены."
            ) from exc
        except SigningRegistryError as exc:
            raise ConfigurationError("Invalid or unavailable signing profile.") from exc
        except _keystore.KeystoreError as exc:
            raise KeyStoreError(
                "Ключ недоступен в хранилище ключей."
            ) from exc
        except _InternalConfigurationError as exc:
            raise IntegrityError(
                "Проверка целостности защищённых артефактов не пройдена."
            ) from exc
        except _restore.RestoreError as exc:
            raise RestoreError("Восстановление невозможно.") from exc
        except Exception as exc:  # noqa: BLE001
            raise RestoreError("Восстановление невозможно.") from exc

        restored_text = result.restored_text
        if restored_text is None:
            raise RestoreError("Восстановление не вернуло результат.")

        if docx_output is not None:
            if result.docx_bytes is None:
                raise RestoreError("DOCX restore did not produce a document.")
            try:
                _pipeline._write_atomic(docx_output, result.docx_bytes, overwrite=False)
            except OSError:
                raise RestoreError("Could not create the restored DOCX.") from None

        if xlsx_output is not None:
            if result.xlsx_bytes is None:
                raise RestoreError("XLSX restore did not produce a workbook.")
            try:
                _pipeline._write_atomic(xlsx_output, result.xlsx_bytes, overwrite=False)
            except OSError:
                raise RestoreError("Could not create the restored XLSX.") from None

        return RestoredPayload(
            text=restored_text,
            correlation_id=effective_id,
            tokens_restored=result.tokens_found_count,
            tokens_missing=result.tokens_missing_count,
        )

    def discard(self, context: RestoreContext) -> None:
        """Release protected artifacts after verifying context ownership.

        Checks bind this facade's trusted base, containment, an actual directory without
        links, ownership marker and authentication code to the pinned filesystem object
        (ADR-34). Unverified context does not authorize recursive deletion. Removal uses
        the verified entity, not a newly resolved path; platform mechanisms differ.
        Failure to prove pinning fails closed and may leave a quarantine directory under
        the documented threat model. No key-store access is needed after rotation or
        key deletion. Already removed workspaces are idempotent, without an error.
        With keep_artifacts enabled, the consumer remains responsible for removal.

        Raises:
            RestoreError: Context foreign, modified or not verified to own
                its workspace.
        """
        if not context._owned_workspace:
            raise RestoreError(
                "Контекст не управляется этим экземпляром Allonym."
            )

        if self._config.keep_artifacts:
            return

        validated = self._validated_workspace(context)
        if validated is None:
            return
        workspace, secret = validated

        try:
            _trust.remove_verified_workspace(
                workspace, context._handle, secret
            )
        except _trust.ContextTrustError as exc:
            raise RestoreError(
                "Рабочий каталог изменился во время проверки."
            ) from exc

    def _validated_workspace(
        self, context: RestoreContext
    ) -> tuple[Path, str] | None:
        """Проверить владение и вернуть каталог с секретом владения.

        Возвращает ``None``, если удалять нечего. Порядок проверок задан
        fail-closed: доверенная база берётся из конфигурации фасада, а не из
        токена, и только подтверждённый каталог доходит до удаления. Секрет
        возвращается, чтобы граница удаления привязала аутентичность
        контекста к закреплённой сущности, а не к пути.
        """
        context_base = _trust.canonical_path(context._base_dir)
        configured_base = self._config.workspace_dir
        if configured_base is None:
            # OCR and digital PDF use a verified base. Derive it again from the
            # environment, independently of the untrusted context.
            try:
                ocr_base = require_local_ocr_temp()
            except OCRTempError:
                pass
            else:
                if context_base == ocr_base:
                    configured_base = ocr_base
        expected_base = _trust.resolve_trusted_base(configured_base)
        if context_base != expected_base:
            raise RestoreError(
                "Контекст восстановления не признан доверенным."
            )

        workspace = context._workspace_dir
        if not _trust.is_contained(
            expected_base, _trust.canonical_path(workspace)
        ):
            raise RestoreError(
                "Контекст восстановления не признан доверенным."
            )

        try:
            workspace.lstat()
        except OSError:
            return None

        if not _trust.is_real_directory(workspace):
            raise RestoreError(
                "Рабочий каталог не признан принадлежащим контексту."
            )

        secret = _trust.read_owner_secret(workspace, context._handle)
        if secret is None:
            raise RestoreError(
                "Рабочий каталог не признан принадлежащим контексту."
            )

        if not _trust.verify_payload(
            context._payload(), context._signature, secret
        ):
            raise RestoreError(
                "Контекст восстановления не признан доверенным."
            )

        return workspace, secret

    def _load_routing(self) -> _routing.RoutingConfig:
        """Загрузить конфигурацию маршрутизации для одной операции."""
        try:
            return _routing.load_routing_config(self._config.routing_config_path)
        except _InternalConfigurationError as exc:
            message = (
                exc.public_message if isinstance(exc, ConfigLoadError)
                else "Некорректная конфигурация маршрутизации."
            )
            raise ConfigurationError(message) from exc
        except Exception as exc:  # noqa: BLE001
            raise ConfigurationError(
                "Не удалось загрузить конфигурацию маршрутизации."
            ) from exc

    def _create_workspace(
        self, handle: str, *, temp_root: Path | None = None,
    ) -> Path:
        """Создать изолированный рабочий подкаталог для одной операции."""
        base = self._config.workspace_dir
        try:
            if base is None:
                return Path(tempfile.mkdtemp(prefix="pgw-", dir=temp_root))
            base.mkdir(parents=True, exist_ok=True)
            workspace = base / f"pgw-{handle}"
            workspace.mkdir(mode=_WORKSPACE_MODE)
            return workspace
        except OSError as exc:
            raise ConfigurationError("Рабочий каталог недоступен.") from exc

    @staticmethod
    def _remove_workspace(workspace: Path) -> None:
        """Удалить рабочий подкаталог операции, не поднимая ошибок."""
        shutil.rmtree(workspace, ignore_errors=True)
