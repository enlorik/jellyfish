import { definePluginEntry } from "openclaw/plugin-sdk/plugin-entry";
import { registerDigest } from "./digest.js";

export default definePluginEntry({
  id: "brave-digest",
  name: "Brave Digest",
  description: "Makes Brave-backed Discord replies shorter, keeping their sources.",
  register: registerDigest,
});
