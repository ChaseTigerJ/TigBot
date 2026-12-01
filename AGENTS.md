# TigBot development boundaries

- Work in ChaseTigerJ/TigBot on tigbot-2.0 only. Never modify main or the
  original Blk-S-Bellamy/TigBot repository.
- Do not deploy, start a real Discord session, use production tokens, or touch
  Ariel's newsletter or its host/account.
- Preserve LICENSE (GPLv3), ATTRIBUTION.md, and original Git history.
- Treat historical databases as private. Never print row values or commit
  databases, logs, credentials, or the private backup outside this checkout.
- Use a fresh TIGBOT_DATA_DIR outside Git. No implicit migration of legacy data.
- Test offline with synthetic data and fake service clients. AI and moderation
  stay disabled by default; privileged intents require explicit configuration.
- Run `.venv/bin/python -m unittest discover -s tests -v` and `git diff --check`.
  Docker and live Discord checks require separate environment/authorization;
  report unrun checks explicitly.
