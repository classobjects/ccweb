# Self-hosted SonarQube Server for ccwebdb

*2026-09-29.* SonarQube tracks the code's quality over time -- issues,
duplication, test coverage and a quality gate -- for the backend and
frontend together. It is a second opinion beside the lint and test gates of
`scripts\ccweb_check.cmd`.

It is a developer tool, not part of the product:

- the developer runs it on this machine through four
  `scripts\ccweb_sonar_*.cmd` scripts;
- the developer reads the dashboard at `http://localhost:9000`;
- the development tool queries it through the SonarQube MCP tools (MCP, the
  Model Context Protocol, is how the development tool calls outside
  services).

It runs locally in Podman containers, so code and analysis data never leave
the machine. The server's host port is the setting `CCWEB_SONAR_PORT`,
default 9000.

Day-to-day commands are in
[runtime-operations-windows.md](../runtime-operations-windows.md#sonarqube-local-server),
*SonarQube (local server)*. On Linux each script has a `.sh` twin
([runtime-operations-linux.md](../runtime-operations-linux.md#sonarqube-local-server)); there podman runs natively and there
is no podman machine to start.

Out of scope: TLS, LAN or CI exposure, user management, auto-start on boot,
and Developer Edition features (branch analysis, PR decoration). Community
Build only.

## Decisions

- **Its own PostgreSQL, not embedded H2.** H2 is for evaluation only: it does
  not support upgrades and can lose data on a version change, which breaks the
  one promise that matters -- issue history persists.
- **Its own PostgreSQL, not the project's cluster** (`.pgdata/`). Reuse would
  couple SonarQube's lifecycle to the project database and put the cluster
  holding collection data within reach of an unrelated schema.
- **cmd scripts, not compose.** Follows the `scripts\ccweb_*.cmd` convention
  and needs no `podman-compose`.
- **SonarScanner, not `sonar analyze`.** `sonar analyze` is a change-set tool
  for the dev loop; populating a server project with issues, duplication,
  coverage and a quality gate needs SonarScanner CLI, run in a container so no
  Java install is needed.

## Architecture

Containers on a private podman network, `sonar-net`:

| Container | Image | Exposure |
|---|---|---|
| `sonar-db` | `postgres:16` | none; network-internal only |
| `sonarqube` | `sonarqube:community` | `127.0.0.1:CCWEB_SONAR_PORT` only |
| scanner | `sonarsource/sonar-scanner-cli` | ephemeral, one run per scan |
| MCP server | `sonarsource/sonarqube-mcp` | ephemeral, stdio to the MCP client |

The database publishes **no host port**, and SonarQube binds **`127.0.0.1`,
not `0.0.0.0`**, so it is unreachable from the LAN whatever the firewall says:
local-only is enforced at the network layer, not merely configured. The scanner
and the MCP server join `sonar-net` and address the server as
`http://sonarqube:9000`.

Named volumes: `sonar-db-data`, `sonarqube-data`, `sonarqube-extensions`,
`sonarqube-logs`.

## Scripts

| Script | Does |
|---|---|
| `ccweb_sonar_start.cmd` | Starts the podman machine if it is not responding (one attempt). Refuses if `CCWEB_SONAR_PORT` is held by anything but its own container. Creates the network and volumes if absent, creates or starts both containers, and polls `/api/system/status` until `UP` (up to 300 tries, sleeping with `ping` between them; first boot takes 1-3 minutes); on timeout prints the last 30 log lines and exits non-zero. |
| `ccweb_sonar_stop.cmd` | Stops both containers, keeps the volumes, and exits non-zero unless `podman ps` confirms both are gone. |
| `ccweb_sonar_scan.cmd` | Fails fast if the server is not responding (it never starts it: an implicit start would make a stale dashboard look current) or `SONAR_TOKEN` is unset. Then, with the ccwebdb conda environment's Python and Node (`ccweb_env.cmd`), runs the backend tests with coverage (on the test cluster, `ccweb_testdb use`), the frontend tests with coverage, and the scanner with the repository mounted at `/usr/src`; refuses to publish if any step fails. |
| `ccweb_sonar_mcp.cmd` | Launches the MCP server for the MCP client over stdio, on `sonar-net`, with the project key `ccweb` and the repository mounted read-only. Checks only `SONAR_TOKEN` (errors to stderr) and writes nothing else to stdout, which would corrupt the protocol stream. |

**Why a separate MCP launcher.** Left to its defaults, the CLI's own
`sonar run mcp` starts its container on the default bridge network with
`SONARQUBE_URL=http://localhost:9000`. There `localhost` is the container
itself, so it dies with `Connection refused`.

sonarqube-cli 1.10 and later can be told otherwise, but only in each user's
own CLI configuration (`mcp.container.network` set to `sonar-net`,
`mcp.container.serverUrl` to `http://sonarqube:9000`), which a clone does
not carry.

`ccweb_sonar_mcp.cmd` holds the same choices in the repository:

- `sonar-net`;
- the server by container name;
- the project key `ccweb`;
- the repository mounted read-only;
- the token passed by name, so it never appears on a command line.

`.mcp.json` (gitignored, hand-edited) points at it. `sonar integrate claude`
overwrites `.mcp.json` with the `sonar run mcp` launcher, which works only
where those two settings are made. The file's contents, to restore it, are
in [SonarQube (local server)](../runtime-operations-windows.md#sonarqube-local-server).

## Configuration

`sonar-project.properties` at the repository root:

- `sonar.projectKey=ccweb`
- `sonar.sources=backend/app,frontend/src` (Alembic's generated migrations,
  under `backend/alembic`, lie outside it)
- `sonar.tests=backend/tests,frontend/src`, with `sonar.test.inclusions`
  naming `backend/tests/**`, `*.test.js`, `*.test.jsx` and `src/test/**`.
  Frontend tests sit beside their components, and without the inclusion they
  count as uncovered source. The inclusion narrows every test root, so the
  backend's tests are named in it too.
- `sonar.python.version=3.13`, `sonar.python.coverage.reportPaths=coverage.xml`
- `sonar.javascript.lcov.reportPaths=frontend/coverage/lcov.info`
- `sonar.exclusions=frontend/dist/**,frontend/node_modules/**`

**Coverage paths must resolve inside the scanner's container.** The scan
script runs, from the repository root:

```console
python -m pytest --cov=backend/app --cov-report=xml:coverage.xml
```

with `relative_files = true` under `[tool.coverage.run]` in `pyproject.toml`.
All three are needed (the repository root, the command, the setting):

- coverage.py records absolute paths by default, and the scanner reads
  `coverage.xml` inside a container where the repository is mounted at a
  different absolute path. The mismatch does not error. It reports 0%
  coverage, which reads as clean code rather than a broken pipeline.
- Running from `backend\` (as `ccweb_check.cmd` does) records `app/...`
  paths that `backend/app` cannot map, with the same silent result.

The frontend's `vitest run --coverage` writes `frontend/coverage/lcov.info`.

Ignored by git: `coverage.xml`, `.scannerwork/`, `frontend/coverage/`,
`.mcp.json`, and `.sonar/` wherever the `sonar` CLI makes it.

**Rules.** Every language but JavaScript is analyzed with the server's
built-in `Sonar way` profile. JavaScript's profile is `ccwebdb way`:

- a child of `Sonar way`, so it follows the built-in's changes;
- with one rule switched off -- `javascript:S6846`, which forbids the
  `accesskey` attribute. The console gives its fields Alt letters on
  purpose, and that attribute is how.

The profile lives in the server's own database, not in this repository. A
server built afresh needs it made again: in Quality Profiles, create it for
JavaScript, set `Sonar way` as its parent, deactivate the rule, and make it
the project's.

## Authentication

The scanner and MCP containers cannot read the host keychain, so both take
`SONAR_TOKEN` from the environment. SonarQube ships `admin` / `admin` and
forces a password change at first login, a manual browser step. The steps to
log in, generate a token and set it are in
[SonarQube (local server)](../runtime-operations-windows.md#sonarqube-local-server).

## Verifying it works

Check through a different channel than the configuration -- a written config
proves nothing about whether a container starts or a report is read:

- `/api/system/status` returns `UP`.
- A scan completes and the dashboard shows the project.
- **Coverage is non-zero.** 0% means the report was never mapped, the most
  common silent failure in this wiring.
- The quality gate is queryable.
- The `mcp__sonarqube__*` tools load after the development tool restarts.
