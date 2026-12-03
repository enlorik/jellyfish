# Brave digest for Discord
Jellyfish still runs its existing Brave research and uses its existing agent model and thinking settings. Before replying to a factual Discord lookup, it can send a grounded draft to one tool-free completion. The formatter puts the point first, uses up to three short labeled bullets instead of a table, and keeps clickable source links. It can only use original Brave links that the draft cited; no lookup, external posting, or provider change is introduced. If formatting fails or takes over 4.5 seconds, Jellyfish can answer normally with short bullets and links.

Example layout (illustrative, not a live lookup):

**The free tier covers personal projects, but has a monthly cap.**

• **What’s included:** You can run one project. (1)
• **Watch out:** Extra usage is billed separately. (2)

Sources: [1 · example.org](https://example.org/plans) · [2 · example.org](https://example.org/billing)

## Checks and rollout

- Run `node --test test/brave-digest.test.mjs`. Fixtures cover the actual `web_search` result shape, host turn/session scoping, citations, invalid replies and timeout fallback; no provider credentials or Discord connection are needed.
- The repo Docker image contains `/app/plugins/brave-digest`. Its Railway config explicitly allows the local plugin, and preserves the existing agent model, thinking, Brave and Discord settings.
- Verify that the real deployment applies this config and loads the plugin before testing a user-visible reply. If production is using a volume-managed entrypoint, verify which config it consumes; do not overwrite that entrypoint, copy a whole template over live settings, or start a second gateway with the live Discord token.
- Check normal chat is unchanged. For an authorized test, run a harmless Brave factual question and verify the actual delivered message: first-line conclusion, no table pipes, short bullets, and working original links. Do not treat the repository tests alone as live validation.
- Roll back by restoring the prior config (or removing only this plugin load/allow/entry and its prompt instruction) and reloading the same gateway.
