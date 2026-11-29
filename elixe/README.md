# Elixe • Antinuke (JavaScript)

This is the isolated Node.js security build. It does not replace the existing production entrypoint.

## Run
Set `DISCORD_TOKEN`, `CLIENT_ID`, and `DATABASE_URL` in the test service. Use Node.js 20+, run `npm install`, `node elixe/deploy-commands.js`, then `node elixe/index.js`.

Enable Server Members Intent. Grant View Audit Log, View Channels, Send Messages, Embed Links and Manage Channels (only for manual lockdown). Do not grant Administrator.

## Commands
`/shield status`, `/shield logs`, `/shield trust-add`, `/shield trust-remove`, `/shield trust-list`, `/shield threshold`, `/shield lockdown`, `/shield unlock`.

## Scope and limitations
Elixe watches Discord audit-log events, detects bursts, alerts on destructive actions, detects join spikes, and warns if its own key permissions are removed. Config is stored in PostgreSQL. Unattributed events are reported.

It deliberately does not auto-ban, auto-kick, or retaliate. Lockdown is a manual action by a server owner or Manage Server manager. Discord owners, compromised hosting credentials, platform outages, API delays, hierarchy limits, and permission changes outside the bot's control cannot be neutralized by bot code. Alerts are indicators for human review, not proof.

Before deployment, validate with a dedicated test server, test role hierarchy, and verify PostgreSQL backups. Keep the old production service untouched until a separate test deployment passes.
