# Paradoxplus Python migration

## Safety status

This branch is an isolated migration workspace. The Node.js implementation on `main` remains the production source of truth. No Railway settings, production environment variables, database rows, or live deployment are changed by this branch.

The Python entry point is deliberately guarded: it refuses to connect to Discord unless `PYTHON_MIGRATION_ENABLE=true` is explicitly set. Do not enable it in production until command, dashboard, persistence, and failover parity tests are complete.

## Completed groundwork

- Python dependency manifest and package layout.
- discord.py client configured with the gateway intents enabled by the current Node.js bot.
- Environment configuration retaining `DISCORD_TOKEN`, `DATABASE_URL`, and `PORT`.
- Startup guard that prevents accidental production gateway connection.
- PostgreSQL schema initialization matching the current recruitment, message archive, shared bot state, and gateway lease tables.
- Python methods for shared JSON state, primary-presence heartbeat, and the existing 20-second fenced lease acquire/renew/release semantics.

## Not yet migrated

1. Wire PostgreSQL initialization and the lease lifecycle into the Discord process, including primary/standby handoff and graceful shutdown.
2. Port recruitment CRUD, message archival, and all remaining persistence methods.
3. Port slash-command registration and interaction handlers.
4. Port prefix commands, message listeners, moderation, anti-nuke, role tools, tickets, recruitment workflows, giveaways, backups, and music integrations.
5. Port dashboard routes, authentication, and UI compatibility.
6. Add automated parity tests and a rollback/runbook, then validate on a separate staging bot and Railway service.

A feature is not considered migrated until its behavior and permissions are tested against the Node.js implementation. Do not point a production Discord token at this incomplete branch.

## Local validation

```bash
python -m compileall -q paradoxplus
pip install -r requirements.txt
```

The compile check does not require Discord credentials. Full startup requires staging credentials and a non-production test bot.
