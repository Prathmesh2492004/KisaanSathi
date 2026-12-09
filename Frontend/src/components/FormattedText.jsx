// Renders the small subset of Markdown the LLM tends to produce (paragraphs,
// headings, bullet / numbered lists with indented sub-bullets, **bold**, *italic*)
// as React elements, without injecting raw HTML.

function inline(text, keyPrefix) {
  const parts = text.split(/(\*\*[^*]+\*\*|\*[^*\s][^*]*\*)/g);
  return parts.map((part, i) => {
    const key = `${keyPrefix}-${i}`;
    if (part.length > 4 && part.startsWith("**") && part.endsWith("**")) {
      return <strong key={key}>{part.slice(2, -2)}</strong>;
    }
    if (part.length > 2 && part.startsWith("*") && part.endsWith("*")) {
      return <em key={key}>{part.slice(1, -1)}</em>;
    }
    return part;
  });
}

// Width of a line's leading whitespace, counting a tab as 4 spaces.
const indentOf = (raw) => raw.match(/^[ \t]*/)[0].replace(/\t/g, "    ").length;

/** Turns the answer text into blocks: { type: "p" | "h", text } or
 *  { type: "ul" | "ol", start, items: [{ text, sub: list | null }] }. */
function parseBlocks(text) {
  const blocks = [];
  let list = null; // the open top-level list
  let afterBlank = false;

  const flushList = () => {
    if (list) blocks.push(list);
    list = null;
  };

  for (const raw of text.split("\n")) {
    const line = raw.trim();
    const bullet = line.match(/^[-*•]\s+(.*)$/);
    const numbered = line.match(/^(\d+)[.)]\s+(.*)$/);

    if (line === "") {
      afterBlank = true;
      continue;
    }

    if (bullet || numbered) {
      const type = bullet ? "ul" : "ol";
      const itemText = bullet ? bullet[1] : numbered[2];
      const last = list?.items[list.items.length - 1];

      // An indented item belongs to the item above it ("1. Step" then "   - detail").
      if (last && indentOf(raw) > 0) {
        if (!last.sub || last.sub.type !== type) {
          last.sub = { type, start: numbered ? Number(numbered[1]) : 1, items: [] };
        }
        last.sub.items.push({ text: itemText, sub: null });
      } else {
        if (!list || list.type !== type) {
          flushList();
          // Keep the model's own numbering, so a list split by a paragraph
          // or a bullet list still continues at 3, 4, ... instead of 1.
          list = { type, start: numbered ? Number(numbered[1]) : 1, items: [] };
        }
        list.items.push({ text: itemText, sub: null });
      }
      afterBlank = false;
      continue;
    }

    // Plain text. An indented line right under a list item continues that item.
    const last = list?.items[list.items.length - 1];
    if (last && !afterBlank && indentOf(raw) > 0) {
      last.text += " " + line;
      continue;
    }

    flushList();
    const heading = line.match(/^#{1,6}\s+(.*)$/);
    blocks.push({ type: heading ? "h" : "p", text: heading ? heading[1] : line });
    afterBlank = false;
  }
  flushList();
  return blocks;
}

function List({ list, keyPrefix }) {
  const Tag = list.type;
  const start = Tag === "ol" && list.start !== 1 ? list.start : undefined;
  return (
    <Tag start={start}>
      {list.items.map((item, j) => (
        <li key={j}>
          {inline(item.text, `${keyPrefix}-${j}`)}
          {item.sub && <List list={item.sub} keyPrefix={`${keyPrefix}-${j}s`} />}
        </li>
      ))}
    </Tag>
  );
}

export default function FormattedText({ text }) {
  return parseBlocks(text).map((b, i) => {
    if (b.type === "ul" || b.type === "ol") return <List key={i} list={b} keyPrefix={String(i)} />;
    if (b.type === "h") return <p key={i} className="msg-heading">{inline(b.text, i)}</p>;
    return <p key={i}>{inline(b.text, i)}</p>;
  });
}
