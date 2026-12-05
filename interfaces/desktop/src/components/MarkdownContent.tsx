import { Fragment, useState, type ReactNode } from "react";
import { FiCheck, FiCopy, FiExternalLink } from "react-icons/fi";
import { openExternalUrl } from "@/lib/native";

export interface MarkdownContentProps {
  content: string;
  className?: string;
}

type Block =
  | { type: "code"; lang: string; code: string }
  | { type: "heading"; level: number; text: string }
  | { type: "blockquote"; lines: string[] }
  | { type: "ul"; items: string[] }
  | { type: "ol"; items: string[] }
  | { type: "hr" }
  | { type: "paragraph"; lines: string[] };

const INLINE_TOKEN_RE =
  /(`[^`\n]+`|\*\*[^*\n]+\*\*|\*[^*\n]+\*|\[[^\]\n]+\]\(https?:\/\/[^\s)]+\)|https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"])/g;

function CodeBlock({ lang, code }: { lang: string; code: string }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard unavailable
    }
  };

  return (
    <div className="my-2 overflow-hidden rounded-lg border border-line/80 bg-void/90">
      <div className="flex items-center justify-between border-b border-line/60 px-3 py-1 text-[10px] text-mute">
        <span className="font-mono-data uppercase tracking-wider">{lang || "code"}</span>
        <button
          type="button"
          onClick={() => void handleCopy()}
          className="flex items-center gap-1 rounded px-1.5 py-0.5 text-mute hover:text-ink transition-colors cursor-pointer"
        >
          {copied ? <FiCheck size={11} className="text-success" /> : <FiCopy size={11} />}
          <span>{copied ? "Copied" : "Copy"}</span>
        </button>
      </div>
      <pre className="overflow-x-auto p-3 text-xs leading-relaxed font-mono-data text-ink">
        <code>{code}</code>
      </pre>
    </div>
  );
}

function ExternalLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      onClick={(e) => {
        if (href.startsWith("http://") || href.startsWith("https://")) {
          e.preventDefault();
          void openExternalUrl(href).catch(() => {
            window.open(href, "_blank", "noopener,noreferrer");
          });
        }
      }}
      className="inline-flex items-center gap-0.5 font-medium text-ember underline decoration-ember/40 underline-offset-2 hover:decoration-ember break-all"
    >
      <span>{children}</span>
      <FiExternalLink size={11} className="inline shrink-0 opacity-75" />
    </a>
  );
}

function renderInline(text: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  let lastIndex = 0;
  let key = 0;

  INLINE_TOKEN_RE.lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = INLINE_TOKEN_RE.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(<Fragment key={key++}>{text.slice(lastIndex, match.index)}</Fragment>);
    }

    const token = match[0];
    if (token.startsWith("`") && token.endsWith("`")) {
      nodes.push(
        <code
          key={key++}
          className="rounded border border-line/60 bg-void/70 px-1.5 py-0.5 font-mono-data text-[0.86em] text-ink"
        >
          {token.slice(1, -1)}
        </code>,
      );
    } else if (token.startsWith("**") && token.endsWith("**")) {
      nodes.push(
        <strong key={key++} className="font-semibold text-ink">
          {token.slice(2, -2)}
        </strong>,
      );
    } else if (token.startsWith("*") && token.endsWith("*")) {
      nodes.push(
        <em key={key++} className="italic">
          {token.slice(1, -1)}
        </em>,
      );
    } else if (token.startsWith("[")) {
      const sep = token.indexOf("](");
      const label = token.slice(1, sep);
      const url = token.slice(sep + 2, -1);
      nodes.push(
        <ExternalLink key={key++} href={url}>
          {label}
        </ExternalLink>,
      );
    } else if (token.startsWith("http://") || token.startsWith("https://")) {
      nodes.push(
        <ExternalLink key={key++} href={token}>
          {token}
        </ExternalLink>,
      );
    } else {
      nodes.push(<Fragment key={key++}>{token}</Fragment>);
    }
    lastIndex = match.index + token.length;
  }

  if (lastIndex < text.length) {
    nodes.push(<Fragment key={key++}>{text.slice(lastIndex)}</Fragment>);
  }
  return nodes;
}

function parseMarkdownBlocks(raw: string): Block[] {
  const lines = raw.replace(/\r\n?/g, "\n").split("\n");
  const blocks: Block[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    if (trimmed.startsWith("```")) {
      const lang = trimmed.slice(3).trim();
      const codeLines: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith("```")) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1;
      blocks.push({ type: "code", lang, code: codeLines.join("\n") });
      continue;
    }

    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      blocks.push({ type: "hr" });
      i += 1;
      continue;
    }

    const headingMatch = /^(#{1,3})\s+(.+)$/.exec(trimmed);
    if (headingMatch) {
      blocks.push({
        type: "heading",
        level: headingMatch[1].length,
        text: headingMatch[2],
      });
      i += 1;
      continue;
    }

    if (trimmed.startsWith(">")) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith(">")) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ""));
        i += 1;
      }
      blocks.push({ type: "blockquote", lines: quoteLines });
      continue;
    }

    if (/^[-*+]\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^[-*+]\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^[-*+]\s+/, ""));
        i += 1;
      }
      blocks.push({ type: "ul", items });
      continue;
    }

    if (/^\d+\.\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^\d+\.\s+/, ""));
        i += 1;
      }
      blocks.push({ type: "ol", items });
      continue;
    }

    const paraLines: string[] = [line];
    i += 1;
    while (i < lines.length) {
      const nextTrimmed = lines[i].trim();
      if (
        !nextTrimmed ||
        nextTrimmed.startsWith("```") ||
        /^#{1,3}\s+/.test(nextTrimmed) ||
        nextTrimmed.startsWith(">") ||
        /^[-*+]\s+/.test(nextTrimmed) ||
        /^\d+\.\s+/.test(nextTrimmed) ||
        /^(-{3,}|\*{3,}|_{3,})$/.test(nextTrimmed)
      ) {
        break;
      }
      paraLines.push(lines[i]);
      i += 1;
    }
    blocks.push({ type: "paragraph", lines: paraLines });
  }

  return blocks;
}

export function MarkdownContent({ content, className = "" }: MarkdownContentProps) {
  const blocks = parseMarkdownBlocks(content || "");

  if (blocks.length === 0) {
    return null;
  }

  return (
    <div className={`space-y-2 leading-relaxed break-words ${className}`}>
      {blocks.map((block, idx) => {
        switch (block.type) {
          case "code":
            return <CodeBlock key={idx} lang={block.lang} code={block.code} />;
          case "hr":
            return <hr key={idx} className="my-2 border-line/60" />;
          case "heading": {
            const cls =
              block.level === 1
                ? "text-base font-semibold tracking-tight text-ink pt-1"
                : block.level === 2
                  ? "text-sm font-semibold text-ink pt-0.5"
                  : "text-xs font-semibold uppercase tracking-wide text-mute pt-0.5";
            return (
              <p key={idx} className={cls}>
                {renderInline(block.text)}
              </p>
            );
          }
          case "blockquote":
            return (
              <blockquote
                key={idx}
                className="border-l-2 border-ember/60 pl-3 text-mute italic space-y-1"
              >
                {block.lines.map((line, lineIdx) => (
                  <p key={lineIdx}>{renderInline(line)}</p>
                ))}
              </blockquote>
            );
          case "ul":
            return (
              <ul key={idx} className="list-disc pl-5 space-y-1 marker:text-ember/70">
                {block.items.map((item, itemIdx) => (
                  <li key={itemIdx}>{renderInline(item)}</li>
                ))}
              </ul>
            );
          case "ol":
            return (
              <ol key={idx} className="list-decimal pl-5 space-y-1 marker:text-mute">
                {block.items.map((item, itemIdx) => (
                  <li key={itemIdx}>{renderInline(item)}</li>
                ))}
              </ol>
            );
          case "paragraph":
            return (
              <p key={idx}>
                {block.lines.map((line, lineIdx) => (
                  <Fragment key={lineIdx}>
                    {lineIdx > 0 && <br />}
                    {renderInline(line)}
                  </Fragment>
                ))}
              </p>
            );
        }
      })}
    </div>
  );
}
