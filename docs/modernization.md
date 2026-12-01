# TigBot 2.0 modernization notes

This development increment starts from commit
`b3f1a9eb6e827d92a6f75be9d39aeed14ffdb253` on
`ChaseTigerJ/TigBot:tigbot-2.0`. It retains the GPL v3 license, original
Blk-S-Bellamy attribution, and Git history. It does not modify the original
repository or `main`, deploy a service, or interact with Ariel's newsletter.

## Legacy audit

| Finding | Consequence and modernization direction |
| --- | --- |
| `TigBot_main.py` called `run()` at import, and `TigBot_run.py` called it again. | Importing started a network session; exiting the first run could start another. Keep one guarded launcher and an import-safe bot factory. |
| The bot requested all gateway intents and sent unsolicited welcome DMs. | Start with only intents needed for explicitly enabled features and keep privileged intents off by default. |
| `/purge` defaulted to one million messages. | Disable moderation by default; use a 10-message default bounded to 1–100, require `confirm=true`, preserve pinned messages, and check permissions at runtime. |
| OpenAI 0.28 made synchronous requests inside an async event. | Use the optional current async SDK, bounded requests, explicit configuration, and no network activity while disabled. |
| AI read recent channel history and logged prompts/responses by default. | Limit requests to the submitted prompt and avoid saving conversations by default. |
| Runtime SQLite was tracked alongside source and addressed relative to the working directory. | Create fresh persistent state outside Git; inspect legacy data separately and never migrate it implicitly. |
| Voice cleanup mixed a single guild ID with multiple channel IDs and mutated the list during iteration. | Track guild/channel pairs, constrain operation to allowed servers and configured categories, and make startup deletion opt-in. |
| Slash utilities waited for message-content replies, and avatar fallback used `ctx.message`. | Use slash options and interaction user data so normal commands do not require privileged message access. |
| The Debian setup script installed obsolete/unbounded packages and modified the host. | Replace the installer with a safe notice; use isolated Python dependencies and optional Compose packaging. |
| No automated tests or CI existed. | Exercise behavior with fake clients and temporary databases before any test-server login. |

The sanitized [database audit](database-audit.md) records findings without exposing
private row values. This audit does not establish that all historical content is
safe to republish; Git history and archive contents require separate treatment.

## Validation boundaries

Local unit tests can establish configuration validation, one-time startup,
permission gates, bounded moderation, database persistence, and optional AI
behavior without network calls. CI broadens Python and dependency coverage and
builds both image variants. Adding a workflow is not evidence that a remote run
has passed; report the actual local and remote checks separately.

Before deployment, use a separate Discord application and a private test server
to verify:

1. Slash-command registration and allowed-server restrictions with privileged
   intents disabled.
2. `/botinfo`, `/avatar`, and administration utilities, including denied access.
3. Moderation remains disabled by default; after explicit enablement, permission
   denial, invalid bounds, and a small deletion work as expected.
4. Join-to-create voice creation, movement, cleanup, reconnects, permissions, and
   persistence after a restart. Confirm unrelated channels are untouched.
5. Optional AI remains inert without configuration; after separate enablement,
   allowed-channel mentions, timeouts, missing credentials, and response limits
   behave as expected using a development API key and a small usage budget.
6. The container can write to its persistent volume as its unprivileged user,
   survives a restart, shuts down cleanly, and excludes all private build inputs.

Remaining work includes any separately approved legacy-data migration, content
review of the historical joke archive, live Discord checks, and deployment
planning. Python 3.14 is not claimed supported until dependency compatibility and
the test matrix have been verified. No production tokens are needed for the
current offline checks.

## Packaging references

The container configuration follows Docker's
[Compose service settings](https://docs.docker.com/reference/compose-file/services/)
and [persistent volumes](https://docs.docker.com/reference/compose-file/volumes/).
The CI permissions follow GitHub's
[workflow syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax).
