import { useEffect, useMemo, useRef, useState } from "react";

const MESSAGE_TYPE = "autopilot-frame-height";
const MIN_HEIGHT = 80;
const MAX_HEIGHT = 640;

/** Reports the document's height to the parent so the frame can fit it. The
 *  frame has an opaque origin, so the parent cannot measure it directly. */
const RESIZE_SCRIPT = `<script>(function () {
  function post() {
    var h = Math.max(document.documentElement.scrollHeight, document.body ? document.body.scrollHeight : 0);
    parent.postMessage({ type: "${MESSAGE_TYPE}", height: h }, "*");
  }
  addEventListener("load", post);
  if (window.ResizeObserver) new ResizeObserver(post).observe(document.documentElement);
  post();
})();</script>`;

/** Base styles for components (HTML snippets, not whole pages), so they match
 *  the chat. The variables are the app's palette; the system prompt tells the
 *  model it can use them. Keep in sync with :root in styles.css. */
const COMPONENT_BASE = `<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  :root {
    --bg: #ffffff; --panel: #f9f9f8; --fill: #f4f4f3; --line: #ebebea;
    --ink: #1a1a1a; --ink-2: #4d4d4d; --muted: #8a8a8a;
    --accent: #2563eb; --ok: #2f9e5b; --bad: #d64545; --warn: #d9822b;
    --radius: 12px; --radius-sm: 8px;
    --sans: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
    --mono: ui-monospace, "SF Mono", Menlo, Consolas, monospace;
    color-scheme: light;
  }
  *, *::before, *::after { box-sizing: border-box; }
  html, body { margin: 0; background: var(--bg); color: var(--ink); }
  body { padding: 14px 16px; font: 14px/1.5 var(--sans); }
  table { border-collapse: collapse; width: 100%; }
  th, td { padding: 7px 10px; border-bottom: 1px solid var(--line); text-align: left; }
  th { font-weight: 600; }
  button, input, select { font: inherit; }
</style></head><body>`;

function isFullDocument(html: string): boolean {
  return /^\s*(<!doctype\s+html|<html[\s>])/i.test(html);
}

function buildDocument(html: string): string {
  if (!isFullDocument(html)) return COMPONENT_BASE + html + RESIZE_SCRIPT + "</body></html>";
  const close = html.search(/<\/body\s*>/i);
  return close === -1 ? html + RESIZE_SCRIPT : html.slice(0, close) + RESIZE_SCRIPT + html.slice(close);
}

/**
 * Renders model-written HTML (or SVG) in a sandboxed iframe.
 *
 * `sandbox="allow-scripts"` without `allow-same-origin` gives the document an
 * opaque origin: its scripts run (charts, small demos) but cannot read this
 * app's cookies, storage or DOM, submit forms, open popups or navigate the
 * page. The HTML can come from web pages the model read, so it must never be
 * rendered into the app's own DOM.
 */
export default function HtmlFrame({ html, title }: { html: string; title: string }) {
  const frame = useRef<HTMLIFrameElement>(null);
  const [height, setHeight] = useState(MIN_HEIGHT * 2);
  const srcDoc = useMemo(() => buildDocument(html), [html]);

  useEffect(() => {
    function onMessage(event: MessageEvent) {
      if (event.source !== frame.current?.contentWindow) return;
      const data = event.data as { type?: unknown; height?: unknown } | null;
      if (data?.type !== MESSAGE_TYPE || typeof data.height !== "number") return;
      setHeight(Math.min(Math.max(Math.ceil(data.height), MIN_HEIGHT), MAX_HEIGHT));
    }
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, []);

  return (
    <iframe
      ref={frame}
      className="preview-frame"
      title={title}
      sandbox="allow-scripts"
      referrerPolicy="no-referrer"
      srcDoc={srcDoc}
      style={{ height }}
    />
  );
}
