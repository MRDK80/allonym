# Installing the CLI and library

[English](INSTALLATION.md) | [Русский](INSTALLATION.ru.md)

Python 3.11 and 3.12 are supported on Linux and Windows. Check the selected
interpreter; `requires-python >=3.11` does not expand the tested matrix.
Use the commands below once
[Allonym 0.8.1 Beta is on PyPI](https://pypi.org/project/allonym/0.8.1/).
Check the release source against
[tag `v0.8.1`](https://github.com/MRDK80/allonym/releases/tag/v0.8.1).
If you use 0.8.0, read the [upgrade guide](#candidate-upgrade) first.

Choose pipx for the CLI: its environment does not expose the library to your
Python project. For the library, use a separate venv and pip. Installation needs
package-index reads; do not disable TLS or use sudo. Doctor makes no
external network requests.
For signed operations, set up the profile and keys with the [first-run example](#first-run-after-installation).

<!-- pgw-section: cli-install -->
## CLI with pipx

The bootstrap venv holds pipx only; the application gets its own pipx environment.
Global Python and shell profiles are unchanged. Paths are obtained from pipx,
so no shell restart or `ensurepath` is needed. An existing pipx installation can
replace the bootstrap venv. See the [official pipx guide](https://pipx.pypa.io/stable/how-to/install-pipx.html).

### Linux (bash)

Start in an empty directory. `ALLONYM_PYTHON` selects an installed 3.11 interpreter
instead of the default 3.12.

<!-- pgw-install-smoke: cli-linux -->
```bash
set -e
Python="${ALLONYM_PYTHON:-python3.12}"
Source="allonym==0.8.1"
"$Python" -m venv .pipx-tools
PipxPython="$PWD/.pipx-tools/bin/python"
"$PipxPython" -m pip install pipx
"$PipxPython" -m pipx install --python "$Python" --index-url https://pypi.org/simple "$Source"
PipxBin="$("$PipxPython" -m pipx environment --value PIPX_BIN_DIR)"
Allonym="$PipxBin/allonym"
Pgw="$PipxBin/pgw"
"$PipxPython" -m pipx list --short
"$Allonym" --help
"$Allonym" --describe
"$Pgw" --describe
"$Allonym" doctor
```

### Windows PowerShell

Check `python --version` or set `$env:ALLONYM_PYTHON` to an installed 3.11/3.12
interpreter. Activation and ExecutionPolicy changes are unnecessary.

<!-- pgw-install-smoke: cli-windows -->
```powershell
$ErrorActionPreference = 'Stop'
$Python = if ($env:ALLONYM_PYTHON) { $env:ALLONYM_PYTHON } else { 'python' }
$Source = 'allonym==0.8.1'
& $Python -m venv .pipx-tools
if ($LASTEXITCODE -ne 0) { throw 'venv failed' }
$PipxPython = Join-Path $PWD '.pipx-tools\Scripts\python.exe'
& $PipxPython -m pip install pipx
if ($LASTEXITCODE -ne 0) { throw 'pipx bootstrap failed' }
& $PipxPython -m pipx install --python $Python --index-url https://pypi.org/simple $Source
if ($LASTEXITCODE -ne 0) { throw 'pipx install failed' }
$PipxBin = & $PipxPython -m pipx environment --value PIPX_BIN_DIR
if ($LASTEXITCODE -ne 0) { throw 'pipx path failed' }
$Allonym = Join-Path $PipxBin 'allonym.exe'
$Pgw = Join-Path $PipxBin 'pgw.exe'
& $PipxPython -m pipx list --short
if ($LASTEXITCODE -ne 0) { throw 'pipx list failed' }
& $Allonym --help
if ($LASTEXITCODE -ne 0) { throw 'help failed' }
& $Allonym --describe
if ($LASTEXITCODE -ne 0) { throw 'describe failed' }
& $Pgw --describe
if ($LASTEXITCODE -ne 0) { throw 'compatibility describe failed' }
& $Allonym doctor
if ($LASTEXITCODE -ne 0) { throw 'doctor failed' }
```

<!-- pgw-section: library-install -->
## Library with venv and pip

Start in a separate empty project directory. Read the version from distribution
metadata: neither `allonym` nor `pgw` has a standalone `--version` flag.

### Linux (bash)

<!-- pgw-install-smoke: library-linux -->
```bash
set -e
Python="${ALLONYM_PYTHON:-python3.12}"
Source="allonym==0.8.1"
"$Python" -m venv .venv
VenvPython="$PWD/.venv/bin/python"
"$VenvPython" -m pip install --index-url https://pypi.org/simple "$Source"
"$VenvPython" -c 'from importlib.metadata import version; from allonym import PrivacyGateway; print(version("allonym"))'
"$VenvPython" -m allonym --help
"$VenvPython" -m allonym --describe
"$VenvPython" -B -m allonym doctor
```

### Windows PowerShell

<!-- pgw-install-smoke: library-windows -->
```powershell
$ErrorActionPreference = 'Stop'
$Python = if ($env:ALLONYM_PYTHON) { $env:ALLONYM_PYTHON } else { 'python' }
$Source = 'allonym==0.8.1'
& $Python -m venv .venv
if ($LASTEXITCODE -ne 0) { throw 'venv failed' }
$VenvPython = Join-Path $PWD '.venv\Scripts\python.exe'
& $VenvPython -m pip install --index-url https://pypi.org/simple $Source
if ($LASTEXITCODE -ne 0) { throw 'pip install failed' }
& $VenvPython -c 'from importlib.metadata import version; from allonym import PrivacyGateway; print(version("allonym"))'
if ($LASTEXITCODE -ne 0) { throw 'import failed' }
& $VenvPython -m allonym --help
if ($LASTEXITCODE -ne 0) { throw 'help failed' }
& $VenvPython -m allonym --describe
if ($LASTEXITCODE -ne 0) { throw 'describe failed' }
& $VenvPython -B -m allonym doctor
if ($LASTEXITCODE -ne 0) { throw 'doctor failed' }
```

## First run after installation

Use the absolute `VenvPython` path from the venv installation example for setup.
Create that venv even if you already installed the CLI with pipx.
Change into a new empty local directory controlled by the owner. On Windows,
check its ACL first so access to the profile is restricted to the owner.
Use a trusted local account with a
[supported system keyring](SECURITY.md#key-handling-and-rotation).
Both examples share the same synthetic input and signing profile.

Save the following code as `setup-example.py` in the empty directory. It creates
the signing profile in a dedicated directory, a detector YAML file, and the
sample input. The email-only YAML is for this synthetic check. Use a detector
configuration suited to the documents you process. The setup uses the internal signing module from the installed
version. Run it once.

```python
from pathlib import Path

from allonym.signing_keys import SigningKeys

root = Path.cwd()
profile = root / "signing-profile"
profile.mkdir(mode=0o700)
keys = SigningKeys(profile)
keys.activate(keys.stage_rotation())

(root / "entities.yaml").write_text("enabled_regex_types: [EMAIL]\n", encoding="utf-8")
(root / "input.txt").write_text("Contact user@example.com", encoding="utf-8")
```

In Bash run `"$VenvPython" setup-example.py`. In PowerShell run
`& $VenvPython setup-example.py`. Continue once setup succeeds.

If you do not have an active manifest-encryption key, create one once.
In Bash run `"$VenvPython" -m allonym key create`. In PowerShell run
`& $VenvPython -m allonym key create`. Reuse an existing key. Keep the profile,
keys, and artifacts local. Select the same profile when restoring later.

### CLI

These commands restore a local reply that consists of the protected text.
They make no network request. With the pipx CLI, you can replace
`VenvPython -m allonym` with the `Allonym` path from the pipx installation example.

Linux (Bash)

```bash
set -e
"$VenvPython" -m allonym prepare "$PWD/input.txt" --out "$PWD/cli-artifacts" \
  --signing-profile "$PWD/signing-profile" --config "$PWD/entities.yaml"
"$VenvPython" -m allonym restore "$PWD/cli-artifacts/prompt.txt" \
  --route "$PWD/cli-artifacts/route.json" --signing-profile "$PWD/signing-profile" \
  --out "$PWD/restored.txt"
cmp "$PWD/input.txt" "$PWD/restored.txt"
```

Windows (PowerShell)

```powershell
$ErrorActionPreference = 'Stop'
$Root = $PWD.Path
$ProfileDir = Join-Path $Root 'signing-profile'
$Entities = Join-Path $Root 'entities.yaml'
$InputFile = Join-Path $Root 'input.txt'
$Artifacts = Join-Path $Root 'cli-artifacts'
$Restored = Join-Path $Root 'restored.txt'
& $VenvPython -m allonym prepare $InputFile --out $Artifacts --signing-profile $ProfileDir --config $Entities
if ($LASTEXITCODE -ne 0) { throw 'prepare failed' }
& $VenvPython -m allonym restore (Join-Path $Artifacts 'prompt.txt') `
    --route (Join-Path $Artifacts 'route.json') --signing-profile $ProfileDir --out $Restored
if ($LASTEXITCODE -ne 0) { throw 'restore failed' }
if ((Get-FileHash $InputFile).Hash -ne (Get-FileHash $Restored).Hash) {
    throw 'Unexpected restored text'
}
```

### Library API

Save this as `library-example.py` in the same directory and run
`"$VenvPython" library-example.py` in Bash or
`& $VenvPython library-example.py` in PowerShell. On success it prints
`Round trip OK` and releases the workspace artifacts with `discard`.

```python
from pathlib import Path

from allonym import GatewayConfig, PrivacyGateway

root = Path.cwd()
original = (root / "input.txt").read_text(encoding="utf-8")
gateway = PrivacyGateway(
    GatewayConfig(
        signing_profile_dir=root / "signing-profile",
        entities_config_path=root / "entities.yaml",
        workspace_dir=root / "api-artifacts",
    )
)
prepared = gateway.prepare(original)
try:
    # Use the protected text as a synthetic local reply.
    if prepared.token_count != 1 or "user@example.com" in prepared.text:
        raise RuntimeError("Unexpected protected text")
    restored = gateway.restore(prepared.text, context=prepared.context)
    if restored.text != original:
        raise RuntimeError("Unexpected restored text")
    print("Round trip OK")
finally:
    gateway.discard(prepared.context)
```

Omitting the profile causes a signed operation to fail even when a user profile
already exists. Prepare also requires a readable detector YAML file. Both
examples pass it explicitly. See [ADR-659](ADR-659-installed-profile.md).

<!-- pgw-section: maintenance -->
## Updating and uninstalling

Use the variables from the corresponding installation example. Run only the
commands you need. Each maintenance block ends by uninstalling the package.

- **Reinstall the same version.** For the CLI, `pipx reinstall allonym` uses
  the recorded source. For the library, uninstall Allonym and repeat the
  `pip install` command with the same `Source` in the same venv.
- **Change versions.** Follow the [upgrade steps](#candidate-upgrade) below.

Uninstall removes the package. Keys, configuration and user files stay in place.
Keep the owner-controlled signing profile, keyring key and local artifact pairs
when changing the installed package. Record the version and release source SHA, then check
`--describe` and a synthetic restore with the same profile and key after the
change. Package reinstall is not an archive migration or key backup; do not use
`allonym key create --force` as an update step. See the
[CLI journey](../examples/06_cli_round_trip.md) for local review and restore.

<a id="candidate-upgrade"></a>

### Testing the 0.8.1 Beta upgrade from 0.8.0

Start a new shell in an empty directory. Use a separate test profile and
synthetic data. For pipx, set these paths **before installing 0.8.0** and keep
them for the entire test. The tool venv alone does not isolate your apps.
Use the block for your shell.

```bash
export PIPX_HOME="$PWD/.pipx-home"
export PIPX_BIN_DIR="$PWD/.pipx-bin"
export PIPX_MAN_DIR="$PWD/.pipx-man"
```

```powershell
$env:PIPX_HOME = Join-Path $PWD '.pipx-home'
$env:PIPX_BIN_DIR = Join-Path $PWD '.pipx-bin'
$env:PIPX_MAN_DIR = Join-Path $PWD '.pipx-man'
```

For the baseline install, use the pipx or library venv example above with
`Source` set to `allonym==0.8.0`. Restore a reply using a synthetic 0.8.0
artifact pair. Save the reply and result for comparison. Keep the profile
at its original path and reuse the same local keys and artifact pair.

In the same shell, reset `Source="allonym==0.8.1"` in Bash or
`$Source = 'allonym==0.8.1'` in PowerShell. Follow only the steps for
your installation method.

- **pipx.** Run only the uninstall command below, then repeat just the
  `pipx install` command above without resetting `Source`. Check for 0.8.1
  with the same `pipx list --short` command. Use the `Allonym` and `Pgw`
  paths from the installation example.
- **venv.** Run only the upgrade command below in the same environment.
  Check for 0.8.1 with the library metadata check above. Use absolute paths to
  `allonym` and `pgw` in the same directory as `VenvPython`. On Windows
  the filenames are `allonym.exe` and `pgw.exe`.

Run both commands with `--describe`. Restore the retained reply to a new
file and compare it with the original result. Prepare a new synthetic
example in a fresh artifact directory and restore to another unused path.
Check that the result matches the input. Close the test shell when done.

If you are upgrading from 0.7.0, review the following changes introduced in 0.8.0.

- **Detector and routing settings.** Select the existing signing profile
  explicitly and supply the detector YAML during prepare. Use one UTF-8
  mapping per settings file. Remove duplicate and unknown keys, expand
  `<<` merges, remove recursive references and correct field types. Quote
  values intended as strings when YAML would interpret them as another type.
  Use `{}` for an explicit file selecting defaults and omit `rules` or use
  `rules: {}` in place of `rules: null`. To select built-in routing, omit
  `--routing` or set `GatewayConfig.routing_config_path=None`. A missing,
  unreadable or invalid routing file supplied explicitly causes a
  configuration error before publishing artifacts. See [ADR-660](ADR-660-routing-config.md)
  and the [public diagnostics](ADR-661-configuration-diagnostics.md).
- **Plain-text restore.** Keep both the reply and the restored text within
  524,288 bytes (512 KiB) each, measured in UTF-8. Signed and explicitly
  selected legacy routes use the limits in strict and lenient mode. A refusal
  produces no new plaintext output. Structured formats retain their own
  limits. See [ADR-669](ADR-669-plain-text-restore-limits.md).
- **Digital PDF.** Use a temporary directory that Allonym can verify is local.
  If verification fails, preparation stops before reading the PDF. Verify a
  local test run and review the full page and transcript before confirming.
  See [ADR-657](ADR-657-local-digital-pdf-temp.md).
- **YAML documents.** Each prepare call reuses its checked input tree and
  independently validates the serialized protected YAML. The document
  format and input limits continue to follow [ADR-440](ADR-440-structured-yaml.md).
  See [ADR-682](ADR-682-yaml-prepare.md).

### pipx, Linux

<!-- pgw-install-smoke: maintain-cli-linux -->
```bash
set -e
"$PipxPython" -m pipx reinstall allonym
"$Allonym" --describe
"$Pgw" --describe
"$PipxPython" -m pipx uninstall allonym
```

### pipx, Windows PowerShell

<!-- pgw-install-smoke: maintain-cli-windows -->
```powershell
& $PipxPython -m pipx reinstall allonym
if ($LASTEXITCODE -ne 0) { throw 'pipx reinstall failed' }
& $Allonym --describe
if ($LASTEXITCODE -ne 0) { throw 'describe after reinstall failed' }
& $Pgw --describe
if ($LASTEXITCODE -ne 0) { throw 'compatibility describe after reinstall failed' }
& $PipxPython -m pipx uninstall allonym
if ($LASTEXITCODE -ne 0) { throw 'pipx uninstall failed' }
```

### Library, Linux

<!-- pgw-install-smoke: maintain-library-linux -->
```bash
set -e
"$VenvPython" -m pip install --upgrade --index-url https://pypi.org/simple "$Source"
"$VenvPython" -m pip uninstall --yes allonym
```

### Library, Windows PowerShell

<!-- pgw-install-smoke: maintain-library-windows -->
```powershell
& $VenvPython -m pip install --upgrade --index-url https://pypi.org/simple $Source
if ($LASTEXITCODE -ne 0) { throw 'pip upgrade failed' }
& $VenvPython -m pip uninstall --yes allonym
if ($LASTEXITCODE -ne 0) { throw 'pip uninstall failed' }
```

<!-- pgw-section: troubleshooting -->
## Verification and troubleshooting

- `allonym --describe` is the primary command/parameter source; `pgw` is a
  compatibility alias. This guide does not
  duplicate its catalog.
- Doctor prints the closed report defined by [ADR-113](ADR-113-safe-doctor.md).
  A keyring WARNING need not mean installation failure: capability does not
  promise an unlocked vault or an existing key. Use an allowed system backend
  per the [security guide](SECURITY.md), without bypassing the allowlist. Do not
  attach configuration, credentials or environment dumps.
- Read-only covers diagnostic checks, configuration and keyring. Normal CPython
  imports may write bytecode caches. Use `-B` before `-m` to exclude those writes,
  as shown in the venv example; this is not a zero-process/OS-write guarantee.
- If `allonym` is not found, use the calculated `Allonym` path, not a same-named executable
  from another Python. For the library use `VenvPython`; pipx does not install the
  API into your application's environment.
- For unsupported Python, install 3.11/3.12 and create a new environment rather
  than changing system packages. Investigate missing-dependency FAILURE in the
  selected environment; do not disable TLS or security controls.
- Set `Source` to `allonym[ocr]==0.8.1` for local OCR or
  `allonym[pdf]==0.8.1` for digital PDF input in the published 0.8.1 Beta.
  Use the [v0.8.1 documentation](https://github.com/MRDK80/allonym/tree/v0.8.1)
  for that package's profiles and the [dependency contract](DEPENDENCIES.md)
  for prerequisites.

Next: the [synthetic quickstart](../examples/01_quickstart.py) and
[examples index](../examples/README.md) from [epic #96](https://github.com/MRDK80/allonym/issues/96).
Repository examples need a separate checkout; wheel installation does not promise
to install them. Keys are created only by your explicit action.

<a id="document-formats"></a>

## Supported source profiles

These are the profiles in the verified source at
[`3376a65`](https://github.com/MRDK80/allonym/commit/3376a658757c0e757d9aca3054472f5f05e49261).
For the expanded profiles, install a wheel or sdist built from a revision that
includes them. Select the input explicitly and check the installed CLI with
`allonym --describe`.
[#726](https://github.com/MRDK80/allonym/issues/726) exercised CSV/TSV,
Office and PDF round trips and measured extraction and detection for the
document and raster fixtures.

| Input | Extra | Accepted profile and result |
| --- | --- | --- |
| Text, JSON, YAML | Base | Text or explicit structured input. Use the same signed context when restoring. |
| CSV, TSV | Base | One strict UTF-8 table with headers. Keep all cell values and their order in the protected response. [CSV](ADR-596-strict-csv.md), [TSV](ADR-597-strict-tsv.md). |
| DOCX | Base | Minimal three-part package with paragraphs and top-level rectangular tables. Protected text may be shared after review. Protected and restored DOCX files stay local. [ADR-722](ADR-722-docx-tables.md). |
| XLSX | Base | One to eight visible text sheets named consecutively from `Sheet1` to `Sheet8`. Review the protected JSON projection. Workbook files stay local. [ADR-723](ADR-723-local-xlsx-sheets.md). |
| PNG/JPEG | `ocr` | One printed RU/EN image up to 10 MiB, 4096 pixels per side and 12 million pixels. Local Tesseract is required. Review raster and transcript. Restore returns text. [OCR setup](image-ocr.md). |
| Digital PDF | `pdf` | One to eight pages, fixed font, one visible RU/EN column per page. Document budgets include 10 MiB input, 128 KiB transcript, 8 MiB previews and a 10-second worker limit. Review each page. Restore returns text. [ADR-724](ADR-724-multipage-digital-pdf.md). |
| Scanned PDF | `ocr` | One full-page baseline JPEG per page. Local Tesseract is required. Review each page in order. Restore returns text. [ADR-737](ADR-737-page-by-page-pdf-scan-ocr.md). |

For scanned PDFs, the page count has no fixed ceiling and worker timeouts apply
per page: 10 seconds for decoding and 15 for OCR. The input snapshot is capped
at 64 MiB, active OCR workspace files at 128 MiB, and the complete transcript
and protected text at 512 KiB UTF-8 each. The 4096-pixel side and 12-million-pixel
limits apply to each page, as do the 10 MiB cap on the canonical single-page
PDF passed to the decoder and the 128 KiB UTF-8 cap on its transcript.
Both PDF modes and image OCR need verified local
temporary storage. The CLI review window also needs Tk.
Choose the PDF mode that matches the source. A mixed text-and-image PDF is
outside these profiles and a wrong mode is refused.

Open existing signed archives with the matching restore command. Paragraph-only
DOCX retains route 2.5, while tables use 2.7. Single-sheet XLSX retains route
2.6, while multiple sheets use 2.8 and include one-based sheet identifiers in
the protected JSON. Keep `route.json`, `route.json.sig` and `manifest.json`
together. Use separate, non-nested directories for the trusted signing
profile and the artifacts.
Restoring an archive requires access to the Fernet key that encrypted it.
A workbook or document saved again by an Office editor may fall outside the
profile or change the protected projection.

See the [document examples](../examples/README.md#document-formats) and the
[installed-package results, including the extraction and detection measurements](https://github.com/MRDK80/allonym/issues/726#issuecomment-8283363238).

<!-- pgw-section: evidence -->
## Evidence and offline smoke boundary

The [0.8.0 release report](https://github.com/MRDK80/allonym/issues/691#issuecomment-8228389842)
records clean venv installs of the PyPI wheel and sdist on Linux and Windows.
The offline Windows checks used files downloaded on Linux.

The installation smoke test runs the marked Bash and PowerShell blocks in
fresh directories. The installer may use the network. The `doctor` command
performs limited read-only checks. A separate test (#112) installs the wheel
and sdist built from the commit under test. Record the SHA, jobs and outcomes
separately for PR and post-merge CI.

Package acquisition is not claimed to work offline. Once dependencies are
installed, the separate synthetic quickstart/scenario tests run with networking
and real keyring access forbidden, disposable home/workspace and an in-memory key.
These checks do not establish real vault readiness. See the tests linked in the
[examples index](../examples/README.md).

Each native block has a 600-second wait, no automatic retry. Process-group/tree
cleanup is best effort, not a hard watchdog or atomic PID-identity guarantee.
Timeout is failure; `cleanup-status.txt` records the cleanup outcome. Windows
process-tree cleanup remains unverified, especially after the shell exits:
investigate before another run rather than claiming successful cleanup.
