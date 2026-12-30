# Agent notes

Home Assistant custom integration `unifi_os` for UniFi OS console and application update status, and for installing an offered firmware or application version. Not the official core `unifi` (Network) integration. Do not merge them.

## HACS / blueprint updates

Diff these when bumping scaffolding (devcontainer, scripts, hassfest/hacs workflow pins, ruff, `hacs.json` keys):

- Template HACS documents: https://github.com/ludeeus/integration_blueprint (`main`)
- `hacs.json` schema and layout: https://www.hacs.xyz/docs/publish/start/ and https://www.hacs.xyz/docs/publish/integration/
- CI bar for a later default-store listing: https://www.hacs.xyz/docs/publish/include/ (hassfest + `hacs/action`). We are **not** in `hacs/default`; keep those actions green anyway.
- Brand files live in `custom_components/unifi_os/brand/` (HA 2026.3 brands proxy). Do not PR `home-assistant/brands`. https://developers.home-assistant.io/blog/2026/02/24/brands-proxy-api/
- Tests: https://github.com/MatthewFlamm/pytest-homeassistant-custom-component
- Releases: https://python-semantic-release.readthedocs.io/

Do not copy [scaarup/aula](https://github.com/scaarup/aula) (zip_release, black, extra workflows). That template is older than the official blueprint.

## Product constraints

- Login with **aiounifi only**, then `GET /api/system` on the OS root. Do not use `api.request()` (it prefixes `/proxy/network`). Do not use the Network websocket `SYSTEM` channel for this integration.
- Application install is `POST /api/controllers/{name}/update` with an empty body on the OS root, using the same session headers. Firmware install is `POST /api/firmware/update` with `{"persistFullData": true}` on the OS root. Read-only UniFi accounts can poll. Install needs permission to install updates. `GET /api/system` can succeed with a stale CSRF token; install POST then returns 403. Retry login once on install 401 or 403.
- One console device: **name** = product (`os.model`, e.g. `UDM SE`), **model** = SKU (`os.shortname`). Not the hostname. Config entry title may still be the hostname.
- Unique ids: OS `unifi_os-{mac}`, apps `unifi_app-{mac}-{name}`. Uninstalled apps get no entity.
- Poll every 30 minutes, and every 10 seconds while an application `installState` is `updatePending` or `updating`, or while a UniFi OS firmware update is running. Firmware download progress is published as a percentage. After download, `firmware.progress.state` can be `done` while `firmware.update.state` is still `NOT_STARTED`; keep the Firmware entity in progress without a percentage until the installed version changes. After a successful install, keep the 10-second poll for 5 minutes if the console has not reported that state yet. During a firmware install, a failed `GET /api/system` keeps the last snapshot and stays in progress. After a firmware reboot, keep the last application versions for 5 minutes if UniFi reports an older bundled build, and keep the 10-second poll while that hold is active.
- Version lives in `custom_components/unifi_os/manifest.json`. Python Semantic Release stamps it on a manual Release run.
- Keep `requirements.txt` and `manifest.json` `requirements` in lockstep. Libraries Home Assistant also ships use a minimum (`aiounifi>=…`); exact pins are for packages core does not ship (pytest plugin, ruff).
- Do not add a local “fake updates” preview overlay.
- Do not open a `hacs/default` PR unless explicitly asked.

## Commits and releases

Use Conventional Commits. Actions → **Release** → Run workflow. Select `main` for a stable release. Any other branch publishes a pre-release of the current version with a sanitized branch name (`feat/application-install` → `0.1.1-feat-application-install.1`). Each run on that branch publishes the next pre-release, regardless of commit messages. The version commit is pushed to that branch. HACS does not offer that version as an automatic update; enable **Show beta versions** and pick the tag. Closing the pull request deletes that branch’s pre-releases and tags.

Release authenticates as the GitHub App whose ID is `vars.RELEASE_APP_ID`. That App must stay on the `main` ruleset bypass list so python-semantic-release can push the version commit and tag. `GITHUB_TOKEN` cannot bypass. Pre-release cleanup uses `GITHUB_TOKEN`; deleting a release and tag does not push to `main`.

- `feat:` minor, `fix:` / `perf:` patch, `BREAKING CHANGE:` or `type!:` major
- `chore:`, `docs:`, `ci:`, `refactor:`, `test:`, `style:` do not bump; they are included in the next feat/fix/breaking changelog
- Dependabot PRs use `chore(deps):` and do not bump

## Layout

- Integration: `custom_components/unifi_os/`
- Tests: `tests/` with `pytest-homeassistant-custom-component`
- Local HA: `scripts/develop` + `config/configuration.yaml`
