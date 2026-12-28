# ADR-659. Explicit signing profile for the installed CLI and Library API

Status — the owner approved option A on 29 December 2026 for #659 under #653
and #651.

## Context

The wheel and sdist install the CLI and Library API. Signed preparation and
restoration require a trusted profile registry. Prepare also needs detector
YAML. When the detector option is omitted, the current default path
`config.example/entities.yaml` is relative to the working directory. That file
is absent from an empty working directory after installation. Text restoration
does not use detector settings.

## Decision

- Pass the profile directory with `--signing-profile` in the CLI and
  `GatewayConfig(signing_profile_dir=...)` in the Library API. An existing user
  profile is used when explicitly selected. An omitted, missing, or unusable
  profile causes the signed operation to fail. An invalid explicit selection
  does not fall back to another profile.
- The first-run examples pass the prepared detector YAML through `--config`
  and `entities_config_path`. The current configuration lookup continues to
  use the relative default path when the setting is omitted. Lookup changes
  and rules for missing or invalid configuration belong to #660.
- Package installation creates neither the profile nor the keys. The operator
  provisions the profile once in a trusted local account, in a stable,
  owner-controlled directory outside the artifact tree. On Windows the owner
  supplies an appropriate ACL. The operator creates the manifest-encryption
  key separately. Subsequent runs reuse the same profile and keys. The
  signing key namespace stays bound to the resolved profile path.
- Signed preparation uses the existing profile lock and writes protected
  artifacts in the workspace. A profile or configuration error prevents
  protected artifact publication. The Library API may create a workspace
  subdirectory and attempts cleanup on failure. Error codes, schemas,
  formats, and explicit restore for older unsigned archives stay compatible.

The operator or Library API caller retains control of the profile path.
The considered alternatives were a new opt-in lookup mechanism and automatic
user-profile discovery.

## Verification and documentation

The [English](INSTALLATION.md#first-run-after-installation) and
[Russian](INSTALLATION.ru.md#первый-запуск-после-установки) guides show the CLI
and Library API with synthetic data. The wheel and sdist checks on Linux and
Windows cover an empty working directory, omitted and explicit profile paths,
missing detector YAML, and an exact signed round trip. See the
[Library API contract](LIBRARY_API.md#signing-profile-and-legacy-archives) and
[ADR-150](ADR-150-cli-json-contract.md) for the corresponding public contracts.
