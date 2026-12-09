import { AnimatePresence, motion } from "motion/react";
import { ArrowUp, Check, PencilLine, X } from "lucide-react";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import type { AskTrayProps } from "../openui/ask";

/** Where trays go: a slot just above the composer (App). */
const SLOT_ID = "chooser-slot";

/** The options of a question from the assistant, in a card that slides up
 *  from behind the composer. The last row takes a free-text answer. */
export default function ChooserTray({ open, ...props }: AskTrayProps) {
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  useEffect(() => setSlot(document.getElementById(SLOT_ID)), []);
  if (!slot) return null;
  return createPortal(<AnimatePresence>{open && <TrayCard key="tray" {...props} />}</AnimatePresence>, slot);
}

function TrayCard({ question, options, multiple, onAnswer, onDismiss }: Omit<AskTrayProps, "open">) {
  const [picked, setPicked] = useState<string[]>([]);
  const [typing, setTyping] = useState(false);
  const [other, setOther] = useState("");

  const send = (text: string) => {
    const value = text.trim();
    if (value) onAnswer(value);
  };
  const sendPicked = () => send([...picked, other.trim()].filter(Boolean).join(", "));
  const toggle = (option: string) =>
    setPicked((list) => (list.includes(option) ? list.filter((o) => o !== option) : [...list, option]));

  // Number keys pick an option, Escape closes, unless the user is typing.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const inField = target?.closest("input, textarea, [contenteditable]");
      if (e.key === "Escape" && !typing) return onDismiss();
      if (inField || e.metaKey || e.ctrlKey || e.altKey) return;
      const n = Number(e.key);
      if (Number.isInteger(n) && n >= 1 && n <= options.length) {
        e.preventDefault();
        multiple ? toggle(options[n - 1]) : send(options[n - 1]);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  return (
    <motion.div
      className="tray"
      role="dialog"
      aria-label={question || "Choose an option"}
      initial={{ y: 48, opacity: 0 }}
      animate={{ y: 0, opacity: 1 }}
      exit={{ y: 48, opacity: 0 }}
      transition={{ type: "spring", stiffness: 380, damping: 34 }}
    >
      <div className="tray-head">
        <p className="tray-question">{question || "Choose an option"}</p>
        <button type="button" className="tray-close" onClick={onDismiss} aria-label="Dismiss">
          <X size={16} />
        </button>
      </div>

      <div className="tray-options">
        {options.map((option, i) => {
          const on = picked.includes(option);
          return (
            <button
              key={option}
              type="button"
              className={`tray-option ${on ? "is-picked" : ""}`}
              aria-pressed={multiple ? on : undefined}
              onClick={() => (multiple ? toggle(option) : send(option))}
            >
              <span className={`tray-key ${multiple ? "is-box" : ""}`}>
                {multiple ? on && <Check size={12} strokeWidth={3} /> : i + 1}
              </span>
              <span className="tray-label">{option}</span>
            </button>
          );
        })}

        {typing ? (
          <form
            className="tray-option tray-other is-typing"
            onSubmit={(e) => {
              e.preventDefault();
              multiple ? sendPicked() : send(other);
            }}
          >
            <span className="tray-key">
              <PencilLine size={13} />
            </span>
            <input
              autoFocus
              value={other}
              placeholder="Type something else…"
              onChange={(e) => setOther(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Escape") {
                  setTyping(false);
                  setOther("");
                }
              }}
            />
            {!multiple && (
              <button type="submit" className={`send ${other.trim() ? "is-on" : ""}`} disabled={!other.trim()} aria-label="Send">
                <ArrowUp size={15} strokeWidth={2.25} />
              </button>
            )}
          </form>
        ) : (
          <button type="button" className="tray-option tray-other" onClick={() => setTyping(true)}>
            <span className="tray-key">
              <PencilLine size={13} />
            </span>
            <span className="tray-label">Type something else</span>
          </button>
        )}
      </div>

      {multiple && (
        <div className="tray-foot">
          <button
            type="button"
            className="tray-continue"
            disabled={!picked.length && !other.trim()}
            onClick={sendPicked}
          >
            Continue
          </button>
        </div>
      )}
    </motion.div>
  );
}
