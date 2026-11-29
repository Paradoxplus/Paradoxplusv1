# Elixe public productization — implementation notes

## Current branch
This work is on `elixe-public-foundation`. It is not deployed to the production Railway service.

## What this branch adds
- A public-facing product preview at `/public`, served by the existing dashboard server.
- A per-process rolling latency recorder for security decision processing.
- FastResponse p50/p95/p99/max and <=50ms sample coverage in `/shield status`.
- A per-guild configuration cache to avoid a PostgreSQL round trip for every event after a guild's config is warm.
- Strict Discord snowflake ID validation in the anti-nuke config store.

## Important existing architecture findings
- The root `index.js` is the existing production bot and must remain the only bot process using the production token.
- The root bot already contains a substantial anti-nuke implementation (event handlers, snapshots, role/channel protections, whitelist controls and recovery logic). Many of those handlers are gated by a hardcoded `ANTI_NUKE_GUILD_ID`; this must become per-guild configuration before public use.
- The root implementation includes automatic punitive actions in selected cases. Those policies must be reviewed, made configurable and guarded by stronger evidence before enabling them for customers. A false positive must not trigger irreversible actions.
- The new `elixe/` folder is an isolated alert-first prototype, not the live production anti-nuke system. Do not start it with the same token while the root bot is running.
- `elixe/index.js` is a separate isolated process and must not be started alongside the production bot with the same token.
- The existing root dashboard authenticates with one shared dashboard password and restricts API access to `DASHBOARD_GUILD_ID`. It is not yet a customer portal.
- The public preview is informational only. It does not accept payments, authenticate Discord customers, create subscriptions, or grant entitlements.
- The existing anti-nuke modules need a careful merge into the root bot's event and command lifecycle before public beta. Do not run a second gateway client with the same token.

## FastResponse measurement definition
The current metric measures internal event receipt through the local security decision point, including a cold PostgreSQL config read on the first event for a guild. It excludes Discord API actions, outbound alert delivery, network latency and Discord rate limits. The 50ms goal is an engineering target, not a service guarantee. Report p50, p95 and p99; do not advertise a measured success rate until representative test data exists.

## Required before public beta
1. Refactor the existing root anti-nuke handlers from single-guild gates to per-guild policy/configuration. Reuse and selectively merge the isolated alert-first modules only where they improve the live implementation; do not duplicate event listeners or start a second Discord client.
2. Replace the single-guild dashboard password model with Discord OAuth2 customer sessions and server-owner/manager authorization.
3. Add a payment provider integration, signed webhook verification, idempotent subscription state transitions and grace-period policy.
4. Enforce guild-level entitlements server-side on every configuration and protection operation.
5. Separate owner-only maintenance controls from customer-visible controls.
6. Persist incident history and protection state with tenant isolation.
7. Add bounded queues, event deduplication, cache invalidation across replicas, and observability before horizontal scaling.
8. Run harmless staging tests for permission changes, role/channel changes, join spikes, bot permission loss, database outages and Discord rate limits.
9. Verify bot OAuth install scopes, minimum permissions and Server Members intent in the existing Discord application.

## Safety and reliability rules
- No automatic punitive action based solely on an uncorrelated or unattributed audit event.
- No blanket Administrator permission requirement.
- Never expose another guild's settings, incidents, billing state or snapshots.
- Never claim complete or guaranteed protection.
- If critical detection dependencies fail, show protection as degraded rather than healthy.
