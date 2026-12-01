# TigBot 2.0 — development

[![TigBot checks](https://github.com/ChaseTigerJ/TigBot/actions/workflows/ci.yml/badge.svg?branch=tigbot-2.0)](https://github.com/ChaseTigerJ/TigBot/actions/workflows/ci.yml?query=branch%3Atigbot-2.0)

A multi-use, open-source Discord bot, originally programmed by **Blk-S-Bellamy**.
This modernization lives in [ChaseTigerJ/TigBot](https://github.com/ChaseTigerJ/TigBot),
on the `tigbot-2.0` branch. The [original project](https://github.com/Blk-S-Bellamy/TigBot)
and its attribution are preserved. TigBot remains licensed under **GNU GPL v3**;
see [LICENSE](LICENSE) and [attribution](ATTRIBUTION.md).

This is an incremental development version. Automated tests use fake Discord and
OpenAI clients. A dedicated Discord test-server check is still needed before any
deployment. Do not use production tokens for development.

## Local development

Use Python 3.11–3.13; the container targets 3.13. Run from the repository root:

```sh
python3.13 -m venv .venv
. .venv/bin/activate
python -m pip install --require-hashes -r requirements.txt
PYTHONPATH='TigBot 0_4' python -m unittest discover -s tests -v
```

No Discord or OpenAI token is needed to run the tests. The optional OpenAI SDK is
installed separately:

```sh
python -m pip install --require-hashes -r requirements-ai.txt
```

For a later test-server run, copy `.env.example` to `.env`, make the file readable
only by you (`chmod 600 .env` on macOS/Linux), then fill it locally. Never paste
tokens into chat, source files, command arguments, logs, or Git. The launcher
loads only the repository-root `.env`; existing environment variables take
precedence. Validate the configuration without connecting:

```sh
python 'TigBot 0_4/TigBot_run.py' --check-config
```

When you are ready to connect a separate development bot to its test server:

```sh
python 'TigBot 0_4/TigBot_run.py'
```

The historical `deb_base_setup.sh` has been replaced by a notice directing users
here; it no longer installs packages or changes the host. The old source
directory name is retained to keep this first modernization easy to review.
`CNDBL_0_4.py`, `CNDBL_config.py`, and `TigBot_logging.py` are retained only as
historical reference. The 2.0 runtime does not import them, and the container
does not package them. Their legacy storage and logging behavior is not supported.

## Configuration and defaults

`.env.example` is the configuration reference. In particular:

| Setting | Purpose |
| --- | --- |
| `DISCORD_TOKEN` | Token for a separate development Discord bot. |
| `TIGBOT_GUILD_IDS` | Required comma-separated allowlist of test-server IDs. |
| `TIGBOT_DATA_DIR` | Persistent SQLite directory, outside the Git checkout; defaults to `~/.local/share/tigbot`. |
| `TIGBOT_MODERATION_ENABLED` | Explicit opt-in for `/purge`; disabled by default. |
| `TIGBOT_AI_ENABLED` | Explicit opt-in for AI replies; disabled by default. |
| `TIGBOT_MESSAGE_CONTENT` | Explicit privileged message-content intent opt-in; disabled by default. |
| `TIGBOT_AI_CHANNEL_IDS` | Comma-separated allowlist of channels where an explicit bot mention can request an AI reply. |
| `OPENAI_API_KEY`, `OPENAI_MODEL` | Optional AI credentials and model. No API key is required when AI is disabled. |
| `TIGBOT_VC_CREATION_ID`, `TIGBOT_VC_CATEGORY_ID` | Optional join-to-create voice channel and its destination category. |
| `TIGBOT_VOICE_CLEANUP_ON_STARTUP` | Opt-in cleanup of recorded empty generated channels after a restart; off by default. |
| `TIGBOT_JOKE_DATABASE` | Optional absolute path to a separately reviewed joke database outside the checkout. |

Privileged member/presence intents and automatic welcome DMs have been removed.
Moderation is disabled by default. Once enabled, `/purge` inspects up to 10
messages by default (an explicit amount must be between 1 and 100), preserves
pinned messages, and deletes nothing unless `confirm` is set to `true`. Both
the caller and the bot must have the required permissions in that channel.

AI sends
only an explicitly requested prompt from an allowed channel, with bounded input
and output. It does not silently collect channel history or log conversations.
Enable the matching message-content setting in the Discord Developer Portal only
if using AI message handling. Server roles and channel overrides must grant the
bot only the permissions its enabled features need; do not grant Administrator.

## Data and privacy

The runtime creates a fresh SQLite database outside Git. It does not automatically
load or migrate the historical database. See the sanitized
[database audit](docs/database-audit.md) before considering any migration. Database
files, local configuration, backups, logs, and credentials must remain untracked.
Removing a file from a branch does not erase it from earlier Git history.

The bundled historical joke archive is not extracted or included in the image.
The joke command reports unavailable when no reviewed database is configured.
Back up the persistent data directory while the bot is stopped, or use SQLite's
backup API; do not copy an active database file without its journal/WAL state.

## Docker Compose

Docker is optional for coding and tests. The image runs as an unprivileged user;
Compose uses a persistent named volume at `/data`, a read-only root filesystem,
bounded logs, and no published ports. The build context explicitly excludes
databases, archives, `.env`, Git history, and other private files.

With a local `.env` prepared, these commands validate and build without starting
the bot:

```sh
docker compose --env-file .env config --quiet
docker compose --env-file .env build
```

Do not share the output of `docker compose config` without `--quiet`, because it
can contain secrets. AI dependencies are excluded from the default image. To
include them, set `TIGBOT_INSTALL_AI=true` in `.env` and rebuild; enabling AI at
runtime remains a separate opt-in.

For a later approved test-server run, `docker compose --env-file .env up -d`
starts this bot only. `docker compose down` retains its volume; adding `--volumes`
deletes the stored data. Back up and review before removing volumes. The service
uses `restart: unless-stopped`; stop it explicitly when the test is complete.

## Automated checks and next steps

### Validation of this development increment

The 80-test suite passed locally on Python 3.11, 3.12, and 3.13. The optional SDK
integration check is skipped in the core-only environment; with the SDK installed,
it uses a fake HTTP transport. No live Discord or OpenAI connection was made, and
no production token was used. Docker is unavailable on this workstation, so image
builds and actual Compose validation remain unverified locally. GitHub CI checks
these on Linux; consult the [development-branch runs](https://github.com/ChaseTigerJ/TigBot/actions/workflows/ci.yml?query=branch%3Atigbot-2.0)
for remote test and build results. Live Discord behavior remains unverified.

### Continuous checks

GitHub Actions is configured for `tigbot-2.0` pushes and pull requests, scoped to
this fork. It runs the tests on Python 3.11, 3.12, and 3.13 both with and without the
optional AI SDK, and builds both container variants. The workflow has read-only
repository permissions, receives no production credentials, and never starts,
publishes, or deploys the bot.

`python scripts/check_repository.py` rejects tracked environment files, runtime
databases and database archives, logs, and common private-key filenames. The
inherited `jokes.db.7z` is the only database-archive exception and remains excluded
from the runtime image. This guard does not read file contents, detect embedded
credentials, or scan Git history; its pass is not a general security clearance.

See [modernization notes](docs/modernization.md) for the audit findings and the
remaining test-server checklist. Keep work on `tigbot-2.0`; changes to `main`,
the original repository, deployment hosts, and unrelated services are outside
this development work.
