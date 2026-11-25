import { definePluginEntry } from "openclaw/plugin-sdk/plugin-entry";

const EMOJI_RE = /\p{RGI_Emoji}/gv;

export default definePluginEntry({
  id: "emoji-filter",
  name: "Emoji Filter",
  description: "Strips all emoji from outbound messages",
  register(api) {
    api.on("message_sending", (event) => {
      const text = event.content;
      if (!text) return;
      const stripped = text.replace(EMOJI_RE, "");
      return stripped !== text ? { content: stripped } : undefined;
    });
  },
});
