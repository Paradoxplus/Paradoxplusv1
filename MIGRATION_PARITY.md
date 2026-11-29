# Paradoxplus Python migration — original parity audit

This inventory was generated from the original `main` branch's `index.js` and `deploy-commands.js`.
It is the acceptance checklist for the Python replacement. The Node.js implementation remains the production source of truth until every applicable item is implemented and tested.

## Prefix command branches found in the original message handler

`add`, `addrole`, `afk`, `autoban`, `autoresponder`, `backup`, `ban`, `banlist`, `case-reason`, `clear-reactions`, `clear-warnings`, `demote`, `disconnect`, `dm-optin`, `dm-optout`, `dmall`, `dmoptin`, `dmoptout`, `give`, `giverole`, `help`, `hide`, `howgay`, `inactive-reason`, `kick`, `lock`, `memberjourney`, `message`, `modlog`, `modstats`, `move-member`, `mute`, `nick-reset`, `nickname`, `note`, `notes`, `online`, `ping`, `prefix`, `promote`, `purge`, `purge-attachments`, `purge-bots`, `purge-contains`, `purge-embeds`, `purge-invites`, `purge-links`, `purge-mentions`, `purge-stickers`, `purge-user`, `rank`, `rank-config`, `rank-help`, `rank-history`, `rank-leaderboard`, `rank-panel`, `rank-search`, `rank-stats`, `rankhelp`, `rankhistory`, `rankleaderboard`, `rankpanel`, `rankpredict`, `ranksearch`, `rankstats`, `recruit`, `recruitleaderboard`, `recruits`, `remove`, `remove-strike`, `removerole`, `reset`, `restore`, `revoke`, `role`, `role-add`, `role-help`, `role-remove`, `roleall`, `serverinfo`, `serverpulse`, `set-topic`, `setrank`, `show`, `shutdown`, `si`, `slowmode`, `slowmode-off`, `softban`, `spotlight`, `staffactivity`, `strike`, `strikes`, `take`, `takerole`, `test`, `ticket`, `timeout`, `trigger`, `triggerlist`, `unban`, `unlock`, `unmute`, `unrecruit`, `untimeout`, `unwarn`, `userinfo`, `voice-deafen`, `voice-mute`, `voice-unmute`, `warn`, `warnings`, `welcome`.

## Original slash-command roots

`giveaway`, `ticket`, `ticket-panel`, `selfroles`, `tag`, `welcomeset`, `embed`, `welcome`, `prefix`, `recruit`, `dm-optin`, `dm-optout`, `dmall`, `autoresponder`, `strikes`, `remove-strike`, `strike`, `warn`, `warnings`, `clear-warnings`, `lock`, `unlock`, `slowmode`, `nickname`, `role-add`, `role-remove`, `howgay`, `userinfo`, `serverinfo`, `modstats`, `unban`, `voice-mute`, `voice-unmute`, `disconnect`, `inactive-reason`, `kick`, `ban`, `timeout`, `untimeout`, `purge`, `serverpulse`, `rankpredict`, `staffactivity`, `memberjourney`, `spotlight`, `modlog`, `case`, `case-reason`, `note`, `notes`, `clear-notes`, `softban`, `purge-user`, `purge-bots`, `purge-links`, `purge-invites`, `purge-attachments`, `purge-embeds`, `purge-mentions`, `purge-stickers`, `purge-contains`, `hide`, `show`, `voice-deafen`, `voice-undeafen`, `move-member`, `nick-reset`, `banlist`, `slowmode-off`, `unwarn`, `clear-reactions`, `set-topic`, `recovery`, `temprole`, `roleall`, `autorole`, `tpackenable`, `tpackdisable`, `tpackstatus`, `bot`, `owner`, `antinuke`, `contentguard`, `message-archive`.

## Original Discord event surface

- `ClientReady`
- `InteractionCreate`
- `MessageCreate`, `MessageUpdate`, `MessageDelete`, `MessageBulkDelete`
- `MessageReactionAdd`, `MessageReactionRemove`
- `GuildMemberAdd`, `GuildMemberRemove`, `GuildMemberUpdate`
- `GuildBanAdd`
- `GuildRoleCreate`, `GuildRoleDelete`, `GuildRoleUpdate`
- `ChannelCreate`, `ChannelDelete`, `ChannelUpdate`
- `WebhooksUpdate`
- `GuildEmojiCreate`, `GuildEmojiDelete`, `GuildEmojiUpdate`
- `GuildStickerCreate`, `GuildStickerDelete`, `GuildStickerUpdate`

## Major subsystems requiring explicit parity tests

- Full volume + PostgreSQL backup and restore, including guild config, message archive, recruitment data, and persistent files.
- Anti-nuke audit-log detection, whitelist/bot whitelist, action thresholds, actor locks, containment, alerts and recovery approvals.
- Giveaway create/end/reroll, button entry, eligibility, persistence and restart recovery.
- Ticket setup, panel, type selection, multiple tickets, permissions, close/delete and transcripts.
- Rank detection/config, exclude roles, promotion ceiling, multi-step promote/demote, role history, announcements, audit logs, stats, search, leaderboard and prediction.
- Recruitment/recruit perks, nickname preservation, records, removal, statistics and leaderboard.
- Moderation cases, notes, strikes, warning history, role/voice moderation, bulk purge variants and mod logs.
- Welcome/member journey, autoroles, self-roles/reaction roles, triggers/autoresponders, AFK, DM opt-in/out and announcements.
- Content guard, message archive, spotlight, server pulse, staff activity and recovery.
- Dashboard pages, authentication/authorization, API routes, persistence and operational health.
- Music/Lavalink and all voice lifecycle/error handling.
- Every interaction custom ID, modal, select menu, button, reaction and scheduled/background task.

## Current status

This audit is an inventory, not an implementation claim. Some Python foundations and a subset of cogs exist on `python-migration`, but most original features above are still outstanding. The migration is not production-ready and must not replace the Node.js process yet.
