import { createContext, useContext, useMemo, useState } from "react";
import type { ComponentProps } from "react";
import Markdown from "react-markdown";
import type { ExtraProps } from "react-markdown";
import remarkGfm from "remark-gfm";
import CopyButton from "./CopyButton";
import HtmlFrame from "./HtmlFrame";

type PreviewKind = "html" | "markdown";

const PREVIEW_LANGUAGES: Record<string, PreviewKind> = {
  html: "html",
  htm: "html",
  xhtml: "html",
  svg: "html",
  markdown: "markdown",
  md: "markdown",
};

const LABELS: Record<PreviewKind, string> = { html: "HTML", markdown: "Markdown" };

/** Fence used for bare HTML documents; long, so backticks inside rarely close it. */
const HTML_FENCE = "````";

/**
 * Wraps HTML documents the model wrote without a code fence (a line starting
 * with `<!doctype html` or `<html`, up to `</html>`) in an html fence, so they
 * get a preview instead of being escaped into a wall of tags. Fenced code is
 * left alone. An unfinished document (still streaming) stays in an open fence.
 */
export function fenceBareHtml(text: string): string {
  const out: string[] = [];
  let fence: string | null = null; // marker of the fenced block we are inside
  let inHtml = false;

  for (const line of text.split("\n")) {
    const trimmed = line.trim();
    if (inHtml) {
      out.push(line);
      if (/<\/html\s*>/i.test(trimmed)) {
        out.push(HTML_FENCE);
        inHtml = false;
      }
      continue;
    }
    const marker = /^(`{3,}|~{3,})/.exec(trimmed)?.[1];
    if (marker) {
      if (fence === null) {
        fence = marker;
      } else if (marker[0] === fence[0] && marker.length >= fence.length && trimmed === marker) {
        fence = null;
      }
      out.push(line);
      continue;
    }
    if (fence === null && /^(<!doctype\s+html|<html[\s>])/i.test(trimmed)) {
      out.push(HTML_FENCE + "html", line);
      if (/<\/html\s*>/i.test(trimmed)) out.push(HTML_FENCE);
      else inHtml = true;
      continue;
    }
    out.push(line);
  }
  return out.join("\n");
}

/** The Markdown source being rendered, so a code block can tell whether its
 *  closing fence has arrived yet. */
const SourceContext = createContext("");

type Hast = NonNullable<ExtraProps["node"]>;

function codeOf(pre: Hast): { language: string; code: string } | null {
  const child = pre.children[0];
  if (child?.type !== "element" || child.tagName !== "code") return null;
  const classes = child.properties.className;
  const languageClass = (Array.isArray(classes) ? classes : [])
    .map(String)
    .find((c) => c.startsWith("language-"));
  const code = child.children.map((n) => (n.type === "text" ? n.value : "")).join("");
  return { language: languageClass?.slice("language-".length).toLowerCase() ?? "", code };
}

function isClosed(source: string, node: Hast): boolean {
  const start = node.position?.start.offset;
  const end = node.position?.end.offset;
  if (start === undefined || end === undefined) return true;
  const lines = source.slice(start, end).trimEnd().split("\n");
  return lines.length >= 2 && /^(`{3,}|~{3,})$/.test(lines[lines.length - 1].trim());
}

function PreviewBlock({ kind, code, complete }: { kind: PreviewKind; code: string; complete: boolean }) {
  // null: follow the default (preview once the block is complete).
  const [chosen, setChosen] = useState<"preview" | "source" | null>(null);
  const view = chosen ?? (complete ? "preview" : "source");

  return (
    <div className="preview-block">
      <div className="preview-head">
        <span className="preview-label">{LABELS[kind]}</span>
        <div className="preview-tabs" role="tablist">
          {(["preview", "source"] as const).map((tab) => (
            <button
              key={tab}
              role="tab"
              aria-selected={view === tab}
              className={`preview-tab ${view === tab ? "is-active" : ""}`}
              disabled={tab === "preview" && !complete}
              onClick={() => setChosen(tab)}
            >
              {tab === "preview" ? "Preview" : "Source"}
            </button>
          ))}
        </div>
        <CopyButton text={code} label={`Copy ${LABELS[kind]}`} />
      </div>
      {view === "preview" ? (
        kind === "html" ? (
          <HtmlFrame html={code} title="HTML preview" />
        ) : (
          <div className="md preview-md">
            <Markdown remarkPlugins={[remarkGfm]}>{code}</Markdown>
          </div>
        )
      ) : (
        <pre className="preview-source">
          <code>{code}</code>
        </pre>
      )}
    </div>
  );
}

function Pre({ node, ...props }: ComponentProps<"pre"> & ExtraProps) {
  const source = useContext(SourceContext);
  const block = node ? codeOf(node) : null;
  const kind = block ? PREVIEW_LANGUAGES[block.language] : undefined;
  if (!node || !block || !kind) return <pre {...props} />;
  return <PreviewBlock kind={kind} code={block.code} complete={isClosed(source, node)} />;
}

// Module-level so component identity is stable across streaming re-renders:
// otherwise each new token would remount every preview (and reload iframes).
const COMPONENTS = { pre: Pre };
const REMARK_PLUGINS = [remarkGfm];

/** The assistant's reply: GitHub-flavoured Markdown, with live previews for
 *  HTML, SVG and Markdown code blocks. Raw HTML outside those is escaped. */
export default function MarkdownView({ text }: { text: string }) {
  const source = useMemo(() => fenceBareHtml(text), [text]);
  return (
    <SourceContext.Provider value={source}>
      <Markdown remarkPlugins={REMARK_PLUGINS} components={COMPONENTS}>
        {source}
      </Markdown>
    </SourceContext.Provider>
  );
}
