import { createContext, lazy, Suspense, useContext, useMemo, useState } from "react";
import type { ComponentProps } from "react";
import Markdown from "react-markdown";
import type { ExtraProps } from "react-markdown";
import remarkGfm from "remark-gfm";
import CopyButton from "./CopyButton";

// OpenUI is large, so it loads only when a reply contains a component.
const OpenUIBlock = lazy(() => import("./OpenUIBlock"));

/** The fence language for components; keep in step with FENCE in openui/library.ts. */
const FENCE = "openui";

/** Code-block languages drawn as an OpenUI component. */
const OPENUI_LANGUAGES = new Set([FENCE, "openui-lang"]);

/** Code-block languages shown with a Preview / Source switch. */
const MARKDOWN_LANGUAGES = new Set(["markdown", "md"]);

/** A statement of openui-lang: `name = Expression`. */
const STATEMENT = /^[A-Za-z_]\w*\s*=\s*\S/;

/**
 * Wraps an openui-lang program the model wrote without a code fence (starting
 * at a `root = Component(` line, up to the first line that isn't a statement)
 * in an openui fence, so it is drawn instead of shown as text. Fenced code is
 * left alone. A program still streaming stays in an open fence.
 */
export function fenceBareOpenui(text: string): string {
  const out: string[] = [];
  let fence: string | null = null; // marker of the fenced block we are inside
  let inProgram = false;

  for (const line of text.split("\n")) {
    const trimmed = line.trim();
    if (inProgram) {
      if (STATEMENT.test(trimmed)) {
        out.push(line);
        continue;
      }
      out.push("```");
      inProgram = false;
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
    if (fence === null && /^root\s*=\s*[A-Z]\w*\(/.test(trimmed)) {
      out.push("```" + FENCE, line);
      inProgram = true;
      continue;
    }
    out.push(line);
  }
  return out.join("\n");
}

/** The Markdown source being rendered, so a code block can tell whether its
 *  closing fence has arrived yet. */
const SourceContext = createContext("");

/** Sends the user's choice from a component's chooser. */
const AskContext = createContext<((text: string) => void) | undefined>(undefined);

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

/** A Markdown code block: rendered by default once complete, or its source. */
function MarkdownPreview({ code, complete }: { code: string; complete: boolean }) {
  // null: follow the default (preview once the block is complete).
  const [chosen, setChosen] = useState<"preview" | "source" | null>(null);
  const view = chosen ?? (complete ? "preview" : "source");

  return (
    <div className="preview-block">
      <div className="preview-head">
        <span className="preview-label">Markdown</span>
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
        <CopyButton text={code} label="Copy Markdown" />
      </div>
      {view === "preview" ? (
        <div className="preview-md">
          <Markdown remarkPlugins={REMARK_PLUGINS}>{code}</Markdown>
        </div>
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
  const onAsk = useContext(AskContext);
  const block = node ? codeOf(node) : null;
  if (!node || !block) return <pre {...props} />;
  if (MARKDOWN_LANGUAGES.has(block.language)) {
    return <MarkdownPreview code={block.code} complete={isClosed(source, node)} />;
  }
  if (!OPENUI_LANGUAGES.has(block.language)) return <pre {...props} />;
  return (
    <Suspense fallback={<div className="openui-loading">Loading component…</div>}>
      <OpenUIBlock code={block.code} complete={isClosed(source, node)} onAsk={onAsk} />
    </Suspense>
  );
}

// Module-level so component identity is stable across streaming re-renders:
// otherwise each new token would remount every component.
const COMPONENTS = { pre: Pre };
const REMARK_PLUGINS = [remarkGfm];

/** The assistant's reply: GitHub-flavoured Markdown, with ```openui blocks drawn
 *  as live components and Markdown code blocks previewed. Raw HTML is escaped. */
export default function MarkdownView({ text, onAsk }: { text: string; onAsk?(text: string): void }) {
  const source = useMemo(() => fenceBareOpenui(text), [text]);
  return (
    <SourceContext.Provider value={source}>
      <AskContext.Provider value={onAsk}>
        <Markdown remarkPlugins={REMARK_PLUGINS} components={COMPONENTS}>
          {source}
        </Markdown>
      </AskContext.Provider>
    </SourceContext.Provider>
  );
}
