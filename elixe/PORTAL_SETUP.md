# Elixe customer portal setup

This is a development-branch feature. It is not active on the production Railway deployment until the pull request is reviewed, merged and deployed.

## Discord OAuth2 setup

Use the existing Elixe Discord application.

1. Open Discord Developer Portal → Elixe application → OAuth2 → General.
2. Add the exact redirect URI:
   \`https://paradoxplusv1-production.up.railway.app/auth/discord/callback\`
   If the dashboard later moves to a custom HTTPS domain, update both \`DASHBOARD_URL\` and this redirect URI to match exactly.
3. Keep the client ID and client secret private. Do not put the client secret in website JavaScript or commit it to GitHub.
4. In Railway Variables, configure:
   - \`DISCORD_CLIENT_ID\` — existing application client ID (or existing \`CLIENT_ID\`)
   - \`DISCORD_CLIENT_SECRET\` — OAuth2 client secret for the same application
   - \`DASHBOARD_URL\` — \`https://paradoxplusv1-production.up.railway.app\`
   - \`DASHBOARD_SESSION_SECRET\` — at least 32 random characters; can reuse the existing strong session secret
   - \`DASHBOARD_OAUTH_ENCRYPTION_KEY\` — exactly 64 hexadecimal characters (32 random bytes), used to encrypt Discord access and refresh tokens at rest
   - \`DATABASE_URL\` — existing Neon/Postgres connection string
   - \`ELIXE_INVITE_URL\` — optional existing bot invite URL, only after verifying its scopes and permissions
5. Restart the service after setting variables.

The website requests only \`identify guilds\`. It verifies the user's Discord account and shows servers where the user owns the server or has Manage Server permission. OAuth tokens are encrypted at rest and the browser receives only a random opaque session cookie.

## Routes

- \`/public\` — public product landing page
- \`/app\` — customer portal UI
- \`/auth/discord\` — begins Discord OAuth2
- \`/auth/discord/callback\` — OAuth2 callback
- \`/api/customer/me\` — signed-in Discord identity
- \`/api/customer/servers\` — servers the user can manage and whether Elixe is already present
- \`/api/customer/select-server\` — re-verifies server management permission before selection
- \`/api/billing/plans\` — configured PKR/USD plan prices (empty until prices are inserted)

## Billing foundation

The database migration creates:
- \`elixe_billing_prices\` with PKR and USD price rows, stored as integer minor units
- \`elixe_subscriptions\` for guild-level subscription state
- \`elixe_payment_events\` for provider event idempotency

Checkout is intentionally disabled. No gateway has been selected or configured, no live prices have been inserted, and no payment webhook is active. Safepay is the first provider candidate to evaluate: its subscription documentation explicitly lists PKR and USD plan currencies and says subscriptions should only be activated after verified successful-payment webhook events. Confirm merchant eligibility, settlement terms, exact account currency support and recurring-payment availability directly with Safepay before implementation. Merchant onboarding and settlement-account setup must be handled by an adult who is legally authorized to represent the business. Then implement signature verification, idempotency, refunds, subscription state transitions and webhook replay protection.

## Current limitations

- Customer sign-in and server listing are implemented in this branch but require the OAuth variables and redirect URI above.
- The server selector is a foundation only; per-server configuration UI and entitlement enforcement are not complete.
- The existing production dashboard remains single-server and password-based until a reviewed migration replaces it.
- Do not deploy this branch to production before OAuth configuration and staging validation.
