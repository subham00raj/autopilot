// OpenUI's styles load with the first component (this module is lazy-loaded).
import "@openuidev/react-ui/components.css";
import { Component, useLayoutEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Renderer } from "@openuidev/react-lang";
import { ThemeProvider } from "@openuidev/react-ui";
import type { ActionEvent } from "@openuidev/react-lang";
import { library } from "../openui/library";
import { chatTheme } from "../openui/theme";
import { AskContext, type AskState } from "../openui/ask";
import ChooserTray from "./ChooserTray";

interface Props {
  code: string;
  /** The closing fence has arrived: the component is final. */
  complete: boolean;
  /** Sends the user's choice as their next message. Absent when choosing
   *  isn't possible (an older reply, or a reply is running). */
  onAsk?(text: string): void;
}

/** Keeps a broken component from taking the whole conversation down. */
class Boundary extends Component<{ fallback: ReactNode; children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  componentDidCatch(error: unknown) {
    console.error("OpenUI component crashed", error);
  }
  render() {
    return this.state.failed ? this.props.fallback : this.props.children;
  }
}

/** One field's submitted value as text: a string, a list, or the ticked boxes. */
function valueText(value: unknown): string {
  if (Array.isArray(value)) return value.map(String).join(", ");
  if (value && typeof value === "object") {
    return Object.entries(value)
      .filter(([, on]) => on === true)
      .map(([name]) => name)
      .join(", ");
  }
  return value == null ? "" : String(value);
}

/** The user's reply for an action: the clicked text, plus any form choices
 *  ({ form: { field: { value } } }) as "field: values" lines. */
export function replyText(event: ActionEvent): string {
  const lines: string[] = [];
  for (const fields of Object.values(event.formState ?? {})) {
    if (!fields || typeof fields !== "object") continue;
    for (const [name, field] of Object.entries(fields as Record<string, unknown>)) {
      const value = field && typeof field === "object" && "value" in field ? field.value : field;
      const text = valueText(value);
      if (text) lines.push(`${name}: ${text}`);
    }
  }
  return [event.humanFriendlyMessage, ...lines].filter(Boolean).join("\n");
}

/** An ```openui block from the assistant, drawn as a live component. It renders
 *  progressively while the reply streams in. Choosers in it can be used once,
 *  and only in the latest reply. */
export default function OpenUIBlock({ code, complete, onAsk }: Props) {
  const [answered, setAnswered] = useState(false);
  const [dismissed, setDismissed] = useState(false);
  const interactive = complete && !answered && onAsk !== undefined;
  const ref = useRef<HTMLDivElement>(null);

  const ask: AskState = {
    open: interactive && !dismissed,
    answer: (text) => {
      if (!interactive) return;
      setAnswered(true);
      onAsk(text);
    },
    dismiss: () => setDismissed(true),
    Tray: ChooserTray,
  };

  // A block that only asks a question draws nothing in the message (the
  // question is in the tray), so hide its empty frame.
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const check = () =>
      el.classList.toggle("is-empty", !el.textContent?.trim() && !el.querySelector("svg, canvas, img, input"));
    check();
    const observer = new MutationObserver(check);
    observer.observe(el, { childList: true, subtree: true, characterData: true });
    return () => observer.disconnect();
  }, []);

  const onAction = (event: ActionEvent) => {
    // Only replies to the chat; links and custom actions are ignored.
    if (!interactive || event.type !== "continue_conversation") return;
    const text = replyText(event);
    if (!text) return;
    setAnswered(true);
    onAsk(text);
  };

  return (
    <div ref={ref} className={`openui-block ${interactive ? "" : "is-locked"}`}>
      <Boundary fallback={<pre className="preview-source">{code}</pre>}>
        <AskContext.Provider value={ask}>
          <ThemeProvider mode="light" lightTheme={chatTheme}>
            <Renderer
              response={code}
              library={library}
              // While streaming, OpenUI disables its inputs; reuse that to lock
              // choosers that can no longer be answered.
              isStreaming={!interactive}
              onAction={onAction}
              onError={() => {}}
            />
          </ThemeProvider>
        </AskContext.Provider>
      </Boundary>
    </div>
  );
}
