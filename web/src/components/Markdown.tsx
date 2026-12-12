// Renders text an agent wrote. The agent has been reading the open web, so its text is
// treated as untrusted: no raw HTML, no remote pictures, and only web and mail links.
import ReactMarkdown from "react-markdown";
import type { Components } from "react-markdown";
import remarkGfm from "remark-gfm";

import { cx, threatTone } from "./ui";
import type { Tone } from "./ui";

const PLUGINS = [remarkGfm];
const WEB_LINK = /^(https?:|mailto:)/i;
const THREAT_LINE = /^\s*Threat\s+Level[\s:–-]*(Low|Medium|High)\b/i;
const HTML_LINK = /<a\s+href="(https?:\/\/[^"\s<>]+)"\s*>([^<\n]*)<\/a>/gi;

/**
 * The model sometimes writes a link as an HTML tag. Raw HTML is shown as text, never run,
 * so that one safe shape (a plain web address and plain words) is rewritten as a Markdown
 * link and goes through the same checks as any other. All other HTML stays as text.
 */
function plainLinks(text: string): string {
  return text.replace(
    HTML_LINK,
    (_, url: string, label: string) => `[${label.replace(/[\\[\]]/g, "\\$&")}](<${url}>)`,
  );
}

const EDGE: Record<Tone, string> = {
  ok: "border-ok",
  warn: "border-warn",
  bad: "border-bad",
  idle: "border-idle",
  accent: "border-accent",
};

const LINK =
  "break-words text-accent-ink underline decoration-accent/40 underline-offset-2 " +
  "hover:decoration-accent";

/** The plain words inside a parsed Markdown node. */
function textOf(node: unknown): string {
  if (!node || typeof node !== "object") return "";
  const { type, value, children } = node as { type?: string; value?: unknown; children?: unknown };
  if (type === "text" && typeof value === "string") return value;
  return Array.isArray(children) ? children.map(textOf).join("") : "";
}

function components(highlightThreat: boolean): Components {
  return {
    p({ node, children }) {
      const level = highlightThreat ? THREAT_LINE.exec(textOf(node))?.[1] : undefined;
      if (level) {
        // The verdict on a competitor: set apart, with an edge in the level's own color.
        const tone = threatTone(level[0].toUpperCase() + level.slice(1).toLowerCase());
        return (
          <p className={cx("my-4 rounded-lg border-l-4 bg-sunken px-4 py-3", EDGE[tone])}>
            {children}
          </p>
        );
      }
      return <p className="my-3">{children}</p>;
    },
    a({ href, children }) {
      if (!href || !WEB_LINK.test(href)) return <span>{children}</span>;
      return (
        <a href={href} target="_blank" rel="noopener noreferrer" className={LINK}>
          {children}
        </a>
      );
    },
    img({ src, alt }) {
      // A picture is never loaded: fetching it would tell another site this text was opened.
      const label = alt || "picture";
      if (typeof src !== "string" || !/^https?:/i.test(src)) return <span>{label}</span>;
      return (
        <a href={src} target="_blank" rel="noopener noreferrer" className={LINK}>
          {label}
        </a>
      );
    },
    strong: ({ children }) => <strong className="font-semibold text-ink">{children}</strong>,
    ul: ({ children }) => (
      <ul className="my-3 list-disc space-y-1.5 pl-5 marker:text-faint">{children}</ul>
    ),
    ol: ({ children, start }) => (
      // `start` keeps the numbering when a list resumes after a paragraph in between.
      <ol start={start} className="my-3 list-decimal space-y-1.5 pl-5 marker:text-muted">
        {children}
      </ol>
    ),
    li: ({ children }) => <li className="pl-1 [&>ol]:my-1.5 [&>ul]:my-1.5">{children}</li>,
    h1: ({ children }) => <h4 className="mb-2 mt-6 font-display text-[19px]">{children}</h4>,
    h2: ({ children }) => <h4 className="mb-2 mt-6 font-display text-[19px]">{children}</h4>,
    h3: ({ children }) => <h4 className="mb-2 mt-5 font-display text-[17px]">{children}</h4>,
    h4: ({ children }) => <h5 className="mb-1 mt-4 font-semibold text-ink">{children}</h5>,
    h5: ({ children }) => <h5 className="mb-1 mt-4 font-semibold text-ink">{children}</h5>,
    h6: ({ children }) => <h5 className="mb-1 mt-4 font-semibold text-ink">{children}</h5>,
    hr: () => <hr className="my-5 border-line" />,
    blockquote: ({ children }) => (
      <blockquote className="my-3 border-l-2 border-line-strong pl-4 text-muted">
        {children}
      </blockquote>
    ),
    code: ({ children }) => (
      <code className="rounded bg-sunken px-1 py-0.5 font-mono text-[0.9em]">{children}</code>
    ),
    pre: ({ children }) => (
      <pre className="my-3 overflow-x-auto rounded-lg bg-sunken p-3 text-[13px] [&_code]:bg-transparent [&_code]:p-0">
        {children}
      </pre>
    ),
    table: ({ children }) => (
      <div className="my-3 overflow-x-auto">
        <table className="w-full border-collapse text-left text-sm">{children}</table>
      </div>
    ),
    th: ({ children }) => (
      <th className="border-b border-line-strong py-2 pr-4 font-medium text-muted">{children}</th>
    ),
    td: ({ children }) => (
      <td className="border-b border-line py-2 pr-4 align-top">{children}</td>
    ),
  };
}

const PLAIN = components(false);
const WITH_THREAT = components(true);

const SIZES = { sm: "text-[13px]", md: "text-[15px]", lg: "text-[17px]" };

export function Markdown({
  children,
  size = "md",
  highlightThreat = false,
}: {
  children: string;
  size?: keyof typeof SIZES;
  /** Set apart the paragraph that states a competitor's threat level. */
  highlightThreat?: boolean;
}) {
  return (
    <div className={cx(SIZES[size], "leading-relaxed [&>*:first-child]:mt-0 [&>*:last-child]:mb-0")}>
      <ReactMarkdown remarkPlugins={PLUGINS} components={highlightThreat ? WITH_THREAT : PLAIN}>
        {plainLinks(children)}
      </ReactMarkdown>
    </div>
  );
}
