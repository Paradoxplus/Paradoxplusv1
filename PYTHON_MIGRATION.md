# Paradoxplus Python migration

## Safety status

This branch is an isolated migration workspace. The Node.js implementation on `main` remains the production source of truth. No Railway settings, production environment variables, database rows, or live deployment are changed by this branch.

The Python entry point is deliberately guarded: it refuses to connect to Discord unless `PYTHON_MIGRATION_ENABLE=true` is explicitly set. Do not enable it in production until parity and failover tests are complete.

## Stage 1 — foundation

- Python 3.12-compatible dependency manifest.
- discord.py client with the gateway intents currently enabled by the Node.js bot.
- Environment configuration preserving `DISCORD_TOKEN`, `DATABASE_URL`, `PORT`, and the existing owner ID default.
- Explicit startup guard requiring shared PostgreSQL and an opt-in migration flag.

## Remaining stages — not yet ported

1. PostgreSQL schema, recruitment persistence, shared JSON state, and fenced primary/standby lease behavior.
2. Slash-command registration and all interaction handlers.
3. Prefix commands, message listeners, moderation, anti-nuke, role tools, tickets, recruitment, giveaways, backups, and music integrations.
4. Dashboard routes, authentication, and UI compatibility.
5. Automated parity tests, migration/rollback runbook, and Railway staging validation.

A feature is not considered migrated until its behavior and permissions are tested against the Node.js implementation. Do not point a production Discord token at this incomplete branch.

## Local validation

```bash
python -m compileall -q paradoxplus
pip install -r requirements.txt
```

The compile check does not require Discord credentials. Full startup requires staging credentials and a non-production test bot.
