# Brave digest for Discord
Jellyfish still runs its existing Brave research and uses its existing agent model and thinking settings. Before replying to a factual Discord lookup, it can send a grounded draft to one tool-free completion. The formatter requests two to four short sentences: a star-accented bold conclusion and up to three short labeled details. It preserves uncertainty and exceptions. Sources retain short descriptive labels from the grounded draft, appear once per URL, and use star separators without link previews. Long or unsafe labels become numbered Source labels. It can only use original Brave links that the draft cited; no lookup, external posting, or provider change is introduced. If formatting fails or takes over 4.5 seconds, Jellyfish uses the same compact layout itself. Code blocks bypass formatting.

Example layout (illustrative, not a live lookup):

✦ **The free tier covers personal projects, but has a monthly cap.**

• **What’s included:** You can run one project. (1)
• **Watch out:** Extra usage is billed separately. (2)

[1 · Plans](<https://example.org/plans>) ✧ [2 · Billing](<https://example.org/billing>)

## Checks and rollout

- The manifest must declare `contracts.tools: ["brave_digest"]`. A plugin can appear enabled/loaded in configuration while its tool is absent from the actual agent surface if this discovery contract is missing. The 2026-12-03 DM trace exposed this gap: `web_search` ran, but the DM's saved tool list did not contain `brave_digest`. Verify actual host registration, not just a direct call to `registerDigest`.
- The Discord `message_sending` hook is the final presentation boundary. It uses the existing formatted result directly, or calls the same formatter once if the model skipped the tool. It binds the exact final draft in agent_end and requires the current Discord session or an exact authoritative recipient; ambiguous identical pending replies are left untouched. It skips code blocks and preserves the original message on failure. No model rewrite follows this step. The earlier finalization-hook experiment was replaced after real gateway validation showed it did not preserve the final layout; the existing conversation-hook read grant supports recording only the final draft in agent_end.

- Run `node --test test/brave-digest.test.mjs`. Fixtures cover the actual `web_search` result shape, host turn/session scoping, citations, invalid replies and timeout fallback; no provider credentials or Discord connection are needed.
- The repo Docker image contains `/app/plugins/brave-digest`. Its Railway config explicitly allows the local plugin, and preserves the existing agent model, thinking, Brave and Discord settings.
- Verify that the real deployment applies this config and loads the plugin before testing a user-visible reply. If production is using a volume-managed entrypoint, verify which config it consumes; do not overwrite that entrypoint, copy a whole template over live settings, or start a second gateway with the live Discord token.
- Check normal chat is unchanged. For an authorized test, run a harmless Brave factual question and verify the actual delivered message: first-line conclusion, no table pipes, short bullets, and working original links. Do not treat the repository tests alone as live validation.
- 2026-12-03: a private integration check used two real Brave queries, fetched their official pytest documentation, and passed a grounded draft through this formatter with the installed OpenClaw completion runtime. DeepSeek v4 Flash returned a three-sentence summary in 2.3 seconds, preserving the no-guaranteed-merge caveat and one unique Docs link. This verifies search/model/formatter integration, not a Discord delivery or a device screenshot.
- Roll back by restoring the prior config (or removing only this plugin load/allow/entry and its prompt instruction) and reloading the same gateway.
