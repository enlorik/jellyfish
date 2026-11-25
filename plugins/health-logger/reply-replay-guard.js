// Prevent an old multi-item list being appended to a new-topic answer.
export function stripStaleListSuffix(text, previous, userText) {
  if (/\b(again|repeat|resend|recap|remind|earlier|previous|list|glossary|definitions?)\b/i.test(userText)) return text;
  const normalize = s => s.toLowerCase().replace(/[^\p{L}\p{N}\s]/gu, '').replace(/\s+/g, ' ').trim();
  const lines = text.split('\n');
  const oldLines = previous.flatMap(s => s.split('\n')).map(normalize);
  let start = lines.length, count = 0;
  for (let i = lines.length - 1; i >= 0; i--) {
    if (!lines[i].trim()) continue;
    const line = normalize(lines[i]);
    if (line.split(' ').length < 8 || !oldLines.includes(line)) break;
    start = i; count++;
  }
  if (count < 3 || !lines.slice(0,start).join('\n').trim()) return text;
  const suffix = lines.slice(start);
  if (!suffix.filter(s=>s.trim()).every(s => /^\s*[-*]\s+/.test(s))) return text;
  const words = new Set(normalize(userText).split(' '));
  const labels = suffix.flatMap(s => normalize(s.split(/[—:]/)[0]).split(' ')).filter(s=>s.length>3);
  if (labels.some(s=>words.has(s))) return text;
  return lines.slice(0,start).join('\n').trimEnd();
}
