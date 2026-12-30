import { createElement, type ReactNode } from "react";

type Cite = (ref: string) => ReactNode;

/** Model output stays text, including any HTML in it. References such as [R1] can be drawn as links. */
function inline(text: string, cite?: Cite) {
  return text
    .split(
      /(\*\*.+?\*\*|__.+?__|\*[^*]+\*|\b_[^_]+_\b|`[^`]+`|\[[RCLEP]\d+\])/g,
    )
    .map((s, i) => {
      if (i % 2 === 0) return s;
      if (s.startsWith("["))
        return cite ? <span key={i}>{cite(s.slice(1, -1))}</span> : s;
      if (s.startsWith("`")) return <code key={i}>{s.slice(1, -1)}</code>;
      return s[0] === s[1] ? (
        <strong key={i}>{s.slice(2, -2)}</strong>
      ) : (
        <em key={i}>{s.slice(1, -1)}</em>
      );
    });
}

export function MarkdownRenderer({
  content,
  cite,
}: {
  content: string;
  cite?: Cite;
}) {
  const lines = content.split("\n").map((s) => s.trim());
  const items: ReactNode[] = [];
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (!line) continue;
    const heading = line.match(/^(#{1,6})\s+(.+)/);
    if (heading)
      items.push(
        createElement(
          `h${Math.min(heading[1].length + 2, 5)}`,
          { key: i },
          inline(heading[2], cite),
        ),
      );
    else if (/^([-*]|\d+[.)]) /.test(line)) {
      const ordered = /^\d/.test(line);
      const list = [];
      for (
        ;
        i < lines.length &&
        /^([-*]|\d+[.)]) /.test(lines[i]) &&
        /^\d/.test(lines[i]) === ordered;
        i++
      )
        list.push(
          <li key={i}>{inline(lines[i].replace(/^\S+ /, ""), cite)}</li>,
        );
      items.push(createElement(ordered ? "ol" : "ul", { key: --i }, list));
    } else items.push(<p key={i}>{inline(line, cite)}</p>);
  }
  return <div className="prose">{items}</div>;
}
