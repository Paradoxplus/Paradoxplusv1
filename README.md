# ELIXE — Discord Security & Community Platform

ELIXE is a Discord security and community-management platform built with discord.js v14 and Node.js 20+. Its security product focuses on anti-nuke monitoring, permission-change containment, incident alerts and supported configuration recovery. Community rank-management features remain available alongside the security tools.

## ELIXE Anti-Nuke

ELIXE's anti-nuke event handlers run in servers with an active subscription. Global customer slash commands are published for the security workflow, while the original community server retains its full command set.

### Customer setup

1. Invite ELIXE to the server with the bot and applications.commands scopes.
2. Grant only the permissions needed for the selected protections: View Audit Log, Manage Roles, Manage Channels, Manage Webhooks, Manage Expressions, Ban Members, Kick Members, View Channels, Send Messages and Embed Links.
3. Keep ELIXE's highest role above the roles it must manage.
4. Activate the server's ELIXE plan using an issued access code with `?redeem CODE`.
5. Run `/antinuke setup` and review `/antinuke status`.
6. Set a private alert destination with `/antinuke logs`.
7. Use `/antinuke user-add`, `/antinuke user-remove`, `/antinuke user-list`, `/antinuke bot-add`, `/antinuke bot-remove` and `/antinuke bot-list` to manage per-server trust lists.

### Security and recovery commands

- `/antinuke setup` — check the bot's required permissions.
- `/antinuke status` — inspect protection coverage, permissions and available snapshots.
- `/antinuke logs channel` — choose the private staff alert channel.
- `/antinuke backup-now` — create an immediate supported configuration snapshot.
- `/recovery backups` — list saved channel snapshots.
- `/recovery restore-channel` — recreate a missing channel from a selected snapshot.

### Important platform limits

ELIXE cannot prevent a Discord server owner from using Discord's own owner-level controls. Channel recovery recreates supported configuration with a new channel ID; it does not recreate the original channel ID or restore its full message history. Other recovery features depend on a valid backup, Discord API availability and the bot's role hierarchy. Detection and audit-log attribution are best-effort; no bot can guarantee prevention of every incident.

### Commercial availability

Customer sign-in and server setup are available through the customer portal. Online checkout is not enabled yet; access is currently activated only through an issued ELIXE access code or an authorized subscription grant. Do not advertise live card checkout until payment processing is enabled.


## Progression model

Elixe • As uses **manual progression only**. It does not award XP, grind points, or automatically promote/demote members. Staff members with Manage Roles or Administrator control every rank change.

## Commands

### Member commands
- `/rank [member]` — show a member's configured rank.
- `/rank-panel` — display the server's rank hierarchy.
- `/rank-history member` — show the latest 10 rank changes for a member.
- `/rank-search query` — search members by username or nickname.
- `/rank-stats` — show member counts for configured ranks.
- `/rank-leaderboard` — list up to 10 members with the highest configured ranks.
- `/rank-help` — show command help.

### Staff commands
- `/promote member [reason]` — move a member up one configured rank.
- `/demote member [reason]` — move a member down one configured rank.
- `/setrank member rank [reason]` — assign an exact configured rank.
- `/rank-config add role position` — add a rank; position 1 is lowest.
- `/rank-config remove role` — remove a role from the hierarchy without removing it from members.
- `/rank-config list` — show the configured hierarchy.
- `/rank-config autodetect confirm:false` — preview eligible server roles before import.
- `/rank-config autodetect confirm:true` — import detected roles after reviewing the preview.
- `/rank-config logs channel` — set the audit-log channel.
- `/rank-config clear-logs` — disable audit logging.
- `/rank-config announce channel` — set rank-up announcement channel.
- `/rank-config clear-announcements` — disable rank announcements.
- `/rank-config backup` — download a JSON backup of the server's rank configuration and history.

## Browser dashboard

The dashboard runs in the same Railway service as the bot at the service's public HTTPS domain. It supports Discord sign-in, server selection, rank-role management, detection exclusions, and log/announcement channel settings. The dashboard only displays servers where the signed-in user has Manage Roles or Administrator and Elixe • As is online.

## Prefix commands

Elixe • As also supports the `.` message prefix alongside slash commands:
- `.rank [@member]` — check a member's rank.
- `.promote @member [reason]` / `.demote @member [reason]` — staff rank changes.
- `.setrank @member @rank [reason]` — assign an exact configured rank.
- `.rankpanel` — show the hierarchy.
- `.rankhelp` — show prefix help.

To enable prefix commands, turn on **Message Content Intent** in the Discord Developer Portal (Bot → Privileged Gateway Intents). The bot also needs the **Message Content Intent** gateway intent in code, which is already enabled. Slash commands remain available.

## Setup

1. Use Node.js 20 or newer.
2. Install dependencies with `npm install`.
3. Set `DISCORD_TOKEN` and `CLIENT_ID`. Set `GUILD_ID` for fast guild-scoped command registration during testing.
4. Enable **Server Members Intent** and **Message Content Intent** in the Discord Developer Portal.
5. For the browser dashboard, add these environment variables to Railway: `DASHBOARD_URL` (your public HTTPS Railway domain), `DISCORD_CLIENT_SECRET` (from Developer Portal → OAuth2 → Client Secret), and `DASHBOARD_SESSION_SECRET` (a long random secret). Keep the existing `CLIENT_ID`.
6. In Developer Portal → OAuth2 → Redirects, add the exact URL `https://YOUR-DASHBOARD-DOMAIN/auth/callback` (replace the domain with your Railway domain). The dashboard uses Discord OAuth2 scopes `identify` and `guilds`.
7. Open your Railway public domain in a browser and sign in with Discord. You must have Manage Roles or Administrator in a server, and Elixe • As must already be in that server.
8. Invite the bot with the `bot` and `applications.commands` scopes. Grant only the permissions it needs: Manage Roles, View Channels, Send Messages, Embed Links, and Read Message History.
9. Move the bot's highest role above every rank role it needs to manage.
10. Run `npm start` (the prestart script registers slash commands).


## Elixe Owner Linked Role

Elixe supports a Discord Linked Role that only the configured owner account qualifies for. This is a Discord Linked Role, not a role that the bot can make literally undeletable: Discord requires a server administrator to create the role and add the app's requirement.

1. In Railway, keep the existing `CLIENT_ID`, `DISCORD_TOKEN`, and `DISCORD_CLIENT_SECRET` variables.
2. Set `DISCORD_REDIRECT_URI` to `https://paradoxplusv1-production.up.railway.app/linked-role/callback` (or use your service's actual public HTTPS domain).
3. In Developer Portal → OAuth2 → Redirects, add that exact callback URL.
4. In Developer Portal → General Information, set **Linked Roles Verification URL** to `https://paradoxplusv1-production.up.railway.app/linked-role` using the same public domain.
5. Restart/deploy Elixe. On gateway startup, it registers the `Elixe Owner` boolean metadata field. Check the logs for `[LinkedRoles] Registered Elixe Owner linked-role metadata.`
6. In Discord desktop, open Server Settings → Roles → Create Role. Name it `Elixe • Owner`, open its **Links** tab, add the Elixe app requirement **Elixe Owner**, and set it to true.
7. In Discord's server menu → Linked Roles, open the new role and connect the Discord account belonging to the configured owner.

The callback uses Discord OAuth2 scopes `identify` and `role_connections.write`. Only the account whose ID matches `ELIXE_OWNER_USER_ID` (default: the configured bot owner ID) receives the true metadata value; other accounts receive false. You can override the owner ID with the `ELIXE_OWNER_USER_ID` environment variable. `LINKED_ROLE_STATE_SECRET` is optional; when omitted, Elixe derives the OAuth state signature key from the Discord client secret.

The linked role is still subject to Discord's server-owner and administrator controls. It does not prevent a server owner or higher administrator from deleting the role or changing its requirements.

## Storage

Configuration, rank history, log channel, and announcement channel are shared through Neon PostgreSQL (`paradoxplus_bot_state`). Each host also keeps a local `data/guild-config.json` cache on its persistent volume.

The bot keeps the most recent 1,000 rank changes per server. Backups are downloaded privately as JSON.

## Safety notes

- Role autodetection is a convenience filter, not a guarantee. Always inspect the preview before confirming an import.
- Managed roles, @everyone, roles above the bot, and common staff/utility role names are excluded from autodetection.
- The bot never grants Administrator.
- The bot checks staff and bot role hierarchy before changing member roles.
- Bulk changes and automatic promotions are intentionally not enabled.


## High availability: Railway primary + HOKAS standby

Both hosts must run the **same Git revision** and use the **same Neon `DATABASE_URL`** and **same Discord bot token**. Do not run an older bot build on HOKAS beside the lease-enabled Railway build.

The bot uses a PostgreSQL lease (`paradoxplus_bot_lease`) with a 20-second expiry and a 5-second heartbeat. Only the lease holder logs into Discord. A host that cannot reach Neon stays disconnected. If the active host loses the lease or cannot renew it, it disconnects and exits; the other host takes over after the lease expires. The guild configuration is loaded from Neon after a host acquires the lease, so the standby does not overwrite shared settings with its local files.

### Railway primary

- Keep `DATABASE_URL` pointed at the shared Neon database.
- Railway's `RAILWAY_SERVICE_ID` is used as its instance label when `BOT_INSTANCE_ID` is not set.
- Keep the Railway service running normally.

### HOKAS standby

- Deploy the same repository revision that contains the Neon lease code.
- Set `DISCORD_TOKEN` to the same bot token used by Railway.
- Set `CLIENT_ID` to the same Discord application ID.
- Set `DATABASE_URL` to the same Neon database used by Railway (not HOKAS's local MySQL database).
- Set `BOT_INSTANCE_ID=hokas-standby`.
- Keep the HOKAS process running. It will log `[Failover] STANDBY` and will not connect to Discord while Railway owns the lease.

### Verification

- Active host logs: `[Failover] ACTIVE`
- Standby host logs: `[Failover] STANDBY`
- After a controlled primary outage, standby should acquire the lease and log `ACTIVE`.
- Never test by starting two copies of an older build. Test failover only after both hosts run the lease-enabled revision.
- Keep a current backup before changing hosting or database configuration.
