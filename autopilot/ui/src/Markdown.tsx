import { memo, useMemo, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { Check, Copy } from 'lucide-react';
import hljs from 'highlight.js/lib/core';
import python from 'highlight.js/lib/languages/python';
import javascript from 'highlight.js/lib/languages/javascript';
import typescript from 'highlight.js/lib/languages/typescript';
import bash from 'highlight.js/lib/languages/bash';
import json from 'highlight.js/lib/languages/json';
import xml from 'highlight.js/lib/languages/xml';
import css from 'highlight.js/lib/languages/css';
for (const [name, language] of Object.entries({
  python,
  javascript,
  typescript,
  bash,
  json,
  xml,
  css,
}))
  hljs.registerLanguage(name, language);
function Code({ text, language }: { text: string; language: string }) {
  const [copied, setCopied] = useState(false);
  const html = useMemo(
    () =>
      text.length < 30000 && hljs.getLanguage(language)
        ? hljs.highlight(text, { language, ignoreIllegals: true }).value
        : null,
    [text, language],
  );
  return (
    <div className="code-block">
      <div className="code-toolbar">
        <span>{language || 'code'}</span>
        <button
          className="icon"
          title="Copy code"
          aria-label="Copy code"
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(text);
              setCopied(true);
              setTimeout(() => setCopied(false), 1500);
            } catch {
              setCopied(false);
            }
          }}
        >
          {copied ? <Check size={14} /> : <Copy size={14} />}
        </button>
      </div>
      <pre>
        {html ? (
          <code dangerouslySetInnerHTML={{ __html: html }} />
        ) : (
          <code>{text}</code>
        )}
      </pre>
    </div>
  );
}
export const Markdown = memo(function Markdown({ text }: { text: string }) {
  return (
    <div className="markdown">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        skipHtml
        components={{
          pre: ({ children }) => <>{children}</>,
          code: ({ children, className, ...props }) => {
            const text = String(children);
            return className || text.includes('\n') ? (
              <Code
                text={text.replace(/\n$/, '')}
                language={className?.replace('language-', '') || ''}
              />
            ) : (
              <code {...props}>{children}</code>
            );
          },
          a: ({ children, href }) => (
            <a href={href} target="_blank" rel="noreferrer noopener">
              {children}
            </a>
          ),
          img: ({ alt }) => <span className="muted">{alt || 'Image'}</span>,
        }}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
});
