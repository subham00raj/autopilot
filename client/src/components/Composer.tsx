import { motion } from "motion/react";
import { ArrowUp, Square } from "lucide-react";
import { useLayoutEffect, useRef, useState } from "react";

interface Props {
  busy: boolean;
  onSend(text: string): void;
  onStop(): void;
}

export default function Composer({ busy, onSend, onStop }: Props) {
  const [text, setText] = useState("");
  const ref = useRef<HTMLTextAreaElement>(null);

  // Grow with the text, up to the CSS max-height.
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  }, [text]);

  const submit = () => {
    const value = text.trim();
    if (!value || busy) return;
    onSend(value);
    setText("");
  };

  const ready = text.trim().length > 0;

  return (
    <motion.form
      layout
      transition={{ type: "spring", stiffness: 300, damping: 34 }}
      className="composer"
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
    >
      <textarea
        ref={ref}
        rows={1}
        value={text}
        placeholder="How can I help you today?"
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            submit();
          }
        }}
        autoFocus
      />
      <div className="composer-actions">
        {busy ? (
          <button type="button" className="send is-on" onClick={onStop} aria-label="Stop">
            <Square size={11} fill="currentColor" strokeWidth={0} />
          </button>
        ) : (
          <button type="submit" className={`send ${ready ? "is-on" : ""}`} disabled={!ready} aria-label="Send">
            <ArrowUp size={16} strokeWidth={2.25} />
          </button>
        )}
      </div>
    </motion.form>
  );
}
