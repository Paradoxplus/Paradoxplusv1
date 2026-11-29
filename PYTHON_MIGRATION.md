# Paradoxplus Python migration

## Safety status

This is an isolated migration branch. The Node.js implementation on `main` remains the production source of truth. No Railway deployment, production environment variables, or live database rows have been changed. Do not switch the Railway service to this branch yet.

The Python entry point is deliberately guarded. It refuses to connect to Discord unless `PYTHON_MIGRATION_ENABLE=true` is explicitly set. That flag is for a separate staging bot only until the parity checklist is complete.

## Implemented on this branch

- Python 3.12 dependency manifest and package layout using `discord.py`, `asyncpg`, FastAPI, and Uvicorn.
- Discord client with the gateway intents used by the current Node.js bot.
- Shared PostgreSQL schema initialization for recruitment records, message archive, shared state, and gateway lease.
- Recruitment record/remove/statistics/leaderboard operations.
- Message create/edit/delete archival and archive retrieval.
- Database snapshot export/import with an allowlist and transactional restore.
- Shared guild configuration loading from PostgreSQL, with a local JSON cache and atomic cache writes.
- Primary-presence heartbeat and fenced gateway lease acquire/renew/release. Discord is disconnected if the lease is lost; startup fails closed if PostgreSQL is unavailable.
- FastAPI dashboard port for the existing dashboard page, login/logout, health endpoint, rank overview, role hierarchy/exclusions, and channel settings.
- Hybrid prefix/slash commands for recruitment, unrecruitment, recruiter stats/leaderboards, rank promote/demote/setrank and rank configuration, plus core warn/warnings/unwarn, strike/three-strike demotion, timeout/mute, kick, ban, and purge moderation commands, as well as ping, help, and configurable prefix commands.\n- Owner-only `?shutdown` / `?online` maintenance controls.\n- Mention- and configured-channel-triggered AI chat with per-user cooldowns, bounded channel context, provider error handling, and admin channel controls.
- GitHub Actions checks for Python compilation, cog imports and unit tests (including giveaway duration validation).

## Still incomplete — do not enable production

The original Node.js bot contains substantially more functionality than the currently ported Python subset. In particular, these areas still need porting and parity tests:

1. Remaining rank panels, rank history/search/stats/prediction and automated role synchronization.
2. Remaining moderation and security systems: full case/notes/modlog parity, all purge variants, complete anti-nuke event coverage, channel/role/emoji/sticker recovery and content guard.
3. Tickets, welcome flows, self-roles, autoroles, autoresponders, spotlight, staff activity, member journey, server pulse and complete giveaway option parity.
4. Full backup/restore compatibility tests against production-shaped PostgreSQL and volume data, including larger backup delivery and rollback validation.
5. Music integrations and Lavalink behavior.
6. Full slash-command option parity, permissions, response formatting, command aliases, and event listeners.
7. Full AI provider fallback, usage budgets, richer context controls, and production monitoring. The current AI cog needs `AI_API_KEY` (or `OPENAI_API_KEY`), optionally `AI_BASE_URL` and `AI_MODEL`; provider billing/quotas are separate from ChatGPT subscriptions. No provider is guaranteed unlimited.
8. End-to-end tests against a separate test Discord server and staging PostgreSQL database, plus operational rollback tests.

A feature is not considered migrated merely because a Python command exists. Its permissions, side effects, error handling, persistence, and Discord response behavior must be compared with the Node.js implementation.

## CI and local checks

The branch workflow runs:

```bash
python -m pip install -r requirements.txt
python -m compileall -q paradoxplus
python -m unittest discover -s tests -v
```

Passing CI confirms syntax and the current small unit-test set only. It does not prove feature parity or safe production readiness.

## Staging checklist

1. Create a separate Discord test bot and a separate staging database.
2. Configure staging-only `DISCORD_TOKEN`, `DATABASE_URL`, `BOT_INSTANCE_ID`, and dashboard credentials.
3. Set `PYTHON_MIGRATION_ENABLE=true` only in that staging service.
4. Verify slash-command sync, prefix handling, dashboard login, database persistence, gateway lease failover, and graceful shutdown.
5. Complete the remaining feature ports and regression tests.
6. Compare production and staging backups before any cutover.
7. Keep the Node.js service available for rollback until the Python deployment is proven stable.

The `Procfile.python` is a reference startup command; it is not wired into the current Railway production service.
