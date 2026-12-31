/** Show the small set of formatting the assistant uses, as React elements (never as raw HTML). */
function inline(text) {
  return text.split(/(\*\*[^*]+\*\*|\*[^*\s][^*]*\*|\[\d+\])/).map((part, i) => {
    if (/^\*.*\*$/.test(part)) return <strong key={i}>{part.replace(/^\*+|\*+$/g, "")}</strong>;
    if (/^\[\d+\]$/.test(part)) return <sup key={i}>{part.slice(1, -1)}</sup>;
    return part;
  });
}

export function RichText({ text }) {
  const blocks = [];
  for (const line of text.split("\n")) {
    const item = line.match(/^\s*(?:[-•*]|(\d+)\.)\s+(.*)/);
    const last = blocks.at(-1);
    if (item) {
      const type = item[1] ? "ol" : "ul";
      if (last?.type === type) last.items.push(item[2]);
      else blocks.push({ type, items: [item[2]] });
    } else if (line.trim()) blocks.push({ type: "p", text: line.replace(/^#+\s*/, "") });
  }
  return blocks.map((block, i) => {
    if (block.type === "p") return <p key={i}>{inline(block.text)}</p>;
    const List = block.type;
    return <List key={i}>{block.items.map((item, j) => <li key={j}>{inline(item)}</li>)}</List>;
  });
}

export const time = (value) => new Date(value).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });

export function day(value) {
  const date = new Date(value);
  const daysAgo = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(value).setHours(0, 0, 0, 0)) / 86400000);
  if (daysAgo === 0) return "Today";
  if (daysAgo === 1) return "Yesterday";
  return date.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

export const number = (value) => value.toLocaleString("en-IN");
export const dollars = (value) => `$${value.toFixed(value < 0.1 ? 5 : 2)}`;
