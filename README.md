# UniFi OS for Home Assistant

Custom integration that shows **UniFi OS firmware** and **installed application** update status on a UniFi OS console (UDM, Cloud Gateway, and similar).

This is **not** the official [UniFi Network](https://www.home-assistant.io/integrations/unifi/) integration. Keep both: Network still owns clients, device firmware, and site controls. This integration reads Control Plane update state and can install an offered firmware or application version.

A read-only local user can still show update status when login and `GET /api/system` succeed. Installing firmware or an application needs a local user who can install updates.

## Install with HACS (custom repository)

This repository is not in the HACS default store. Add it as a custom repository:

1. Open **HACS**.
2. Open the three-dot menu and choose **Custom repositories**.
3. URL: `https://github.com/casperbiering/ha-unifi-os`
4. Type: **Integration**
5. Add the repository, then download **UniFi OS**.
6. Restart Home Assistant and add the integration from Settings → Devices & services.

[![Open your Home Assistant instance and show the add custom repository dialog with a specific repository pre-filled.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=casperbiering&repository=ha-unifi-os&category=integration)

Requires Home Assistant 2026.6.0 or newer, HACS 2.0.5 or newer, and a UniFi OS console (not a self-hosted Network application).

## What you get

- One device for the console. The name is the product (for example `UDM SE`); the model is the SKU (for example `UDMPROSE`).
- A **Firmware** update entity for UniFi OS. An offered firmware version can be installed from Home Assistant.
- An update entity for each **installed** application (Network, Protect, Access, and so on). Uninstalled apps are omitted. An updatable application can be installed from Home Assistant.

The integration logs in with [aiounifi](https://github.com/Kane610/aiounifi), then polls `GET /api/system` every 30 minutes. While a firmware or application install is running, it polls every 10 seconds. Firmware download progress is shown as a percentage. After the download finishes, the Firmware entity stays in progress without a percentage until the console reports the new version. After a firmware reboot, the last application versions are kept briefly if UniFi reports an older bundled build.

## Releases

GitHub Releases are the versions HACS offers. Maintainers run **Actions → Release → Run workflow**. Select `main` for a stable release, or any other branch for a pre-release. Version bumps follow [Conventional Commits](https://www.conventionalcommits.org/):

- `feat:` minor
- `fix:` patch
- `BREAKING CHANGE:` / `feat!:` major
- `chore:`, `docs:`, `ci:` do not bump; they appear in the next feat/fix/breaking notes

A pre-release is tagged with the current version and the branch name, for example `0.1.1-feat-application-install.1`. Each Release run on that branch publishes the next pre-release, such as `.2`, regardless of commit messages. The workflow pushes that version commit to the branch, so pull before merging. HACS does not offer this version as an automatic update, because it sorts below the current stable release. Open **UniFi OS** in HACS, enable **Show beta versions**, and pick the pre-release tag. Closing the pull request deletes that branch’s pre-releases and tags.

## Development

Open this repository in a VS Code / Cursor devcontainer, then:

```bash
scripts/setup
scripts/develop   # Home Assistant on port 8123
scripts/lint
python3 -m pytest
```
