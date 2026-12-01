# Legacy database privacy audit

Audited on 2026-11-30 from the `tigbot-2.0` baseline commit
`b3f1a9eb6e827d92a6f75be9d39aeed14ffdb253` in `ChaseTigerJ/TigBot`.
This report contains schema information and aggregate counts only.

## Tracked database findings

The legacy `TigBot 0_4/tigbot.db` is **populated with potentially private server
and conversation data**. It is not an empty template and must not be used as the
initial database for a new installation or included in a container image.

| Table | Rows | Privacy significance |
| --- | ---: | --- |
| `ai_logs` | 59 | All rows have nonempty username, user ID, prompt, response and guild ID fields. |
| `bot_logs` | 169 | All rows have nonempty event, guild ID and guild name fields. |
| `generated_vc_hist` | 6 | All rows have nonempty channel name/ID, username, user ID and guild ID fields. |
| `command_calls` | 0 | Schema can hold command and message information. |
| `generated_vc` | 0 | Schema can hold channel and guild IDs. |
| `image_blacklist` | 0 | Schema can hold rules and role/guild information. |
| `message_blacklist` | 0 | Schema can hold rules and role/guild information. |
| `proxy_history` | 0 | Schema can hold sender, receiver and message information. |
| `proxy_userdata` | 0 | Schema can hold usernames and IDs. |
| `restrictions` | 0 | Schema can hold guild moderation settings. |
| `user_data` | 0 | Schema can hold usernames, nicknames and IDs. |
| `user_message_log` | 0 | Schema can hold message content and IDs. |

There are 234 rows across 12 application tables. The file is 90,112 bytes
(22 pages of 4,096 bytes). SQLite `quick_check` passed. There were no WAL,
shared-memory or rollback-journal sidecar files, and the free-list page count
was zero. A digest comparison before and after inspection confirmed that the
database bytes were unchanged.

Zero free-list pages does **not** prove that deleted content is absent: unused
space inside allocated pages can retain bytes. No forensic carving or raw
content was displayed. This audit does not certify the absence of credentials
inside text, binary data, deleted records or Git history. No stored values were
used as credentials or sent to any service.

## Legacy storage review

The following findings describe the baseline, before modernization:

- `CNDBL_0_4.py` calls `rds()` at import time, creating/opening databases next to
  the source and configuring a log file. Importing it is not a read-only audit.
- `input_one()` binds inserted values, but prints the entire input tuple on
  failure. `cond_input()` also prints values. Error output can expose messages,
  names and identifiers.
- `pop_stored()` interpolates values directly into SQL. Generic query methods
  accept raw SQL, and table names are interpolated without a strict identifier
  boundary. These paths need parameter binding and fixed/validated identifiers.
- Several failure paths leave connection cleanup to garbage collection.
  `apply_db_changes()` references `conn.commit` without calling it.
  `input_mult()` builds placeholders from the number of tables rather than the
  number of columns. The logger's command tuple has six values while
  `command_calls` expects seven.
- Schema drift is already present: the tracked `proxy_history` has a `message`
  column that is absent from `CNDBL_config.py`. `CREATE TABLE IF NOT EXISTS`
  does not implement versioned migrations.
- Conversation logging defaults to enabled in `TigBot_config.py`. It retains
  prompts, responses and user identifiers without a retention policy.
- The legacy storage module's informational banner incorrectly names “GPL
  v4.0”; the repository's actual `LICENSE` is GNU GPL version 3. Keep that license
  and the original authors' attribution when changing the implementation.

## Handling and migration

1. Start modern installations with a newly created, empty SQLite database in a
   persistent data directory outside the Git checkout. Do not copy the tracked
   legacy database automatically. Use a dedicated private directory: new runtime
   directories are created with mode `0700` and database files use `0600`, but
   existing directory permissions are preserved to avoid changing unrelated
   user-managed access. Restrict a preexisting directory yourself before use.
2. Remove the legacy database from the development branch's tracked files and
   exclude databases, sidecars, local environment files, secrets and logs from
   Git and the Docker build context. Excluding a path does not erase its history.
3. Default message/conversation storage to off. Keep only operational state that
   a feature requires, and document retention before enabling additional logs.
4. Back up SQLite consistently using the SQLite backup API or a stopped service;
   copying only the main file during WAL writes can lose committed data.
   Restrict directory and backup permissions. Never upload private backups here.
5. Any future migration must be explicitly reviewed and tested on synthetic
   data, account for actual schema versions, and select only required fields.
   The empty active-channel table provides no state that needs migration now.
6. The database is still recoverable from existing Git commits and may remain in
   other clones or forks. This change does not rewrite history. Coordinate any
   history remediation separately with repository owners; do not modify the
   original repository or stable branch as part of this modernization. If a
   later private investigation finds live credentials, rotate them through the
   relevant service without posting their values.

The `jokes.db.7z` archive is a separate inherited data asset. It was not extracted
or cleared by this audit; do not treat this report as approval of its content,
provenance or redistribution rights.

## Repeatable safe inspection

Run the standard-library tool against an **offline, consistent snapshot**:

```sh
python3 scripts/audit_database.py /private/path/to/offline-snapshot.db
```

It opens with SQLite `mode=ro&immutable=1`, requests query-only mode, checks
integrity, quotes schema identifiers, and prints table/column names, row counts
and page statistics. It never prints row values, query text, file paths or raw
SQLite errors. It refuses missing inputs and snapshots with journal/WAL/SHM
sidecars, checks the file digest before and after, and bounds SQLite work. It
assumes schema names themselves contain no sensitive information; review schema
names privately before sharing its output from arbitrary databases.

`tests/test_database_audit.py` covers synthetic private-value canaries, unchanged
file contents/no new sidecars, missing files, sidecar refusal, safe failure
output and quoted schema identifiers. These tests never load the legacy data.
