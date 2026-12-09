import { motion } from "motion/react";
import { Pencil } from "lucide-react";
import { useLayoutEffect, useRef, useState } from "react";
import CopyButton from "./CopyButton";

interface Props {
  text: string;
  canEdit: boolean;
  /** Replace this message (and everything after it) with the new text. */
  onEdit(text: string): void;
}

export default function UserMessage({ text, canEdit, onEdit }: Props) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(text);
  const ref = useRef<HTMLTextAreaElement>(null);

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  }, [draft, editing]);

  const start = () => {
    setDraft(text);
    setEditing(true);
    requestAnimationFrame(() => {
      const el = ref.current;
      el?.focus();
      el?.setSelectionRange(el.value.length, el.value.length);
    });
  };

  const save = () => {
    const value = draft.trim();
    if (!value || !canEdit) return;
    setEditing(false);
    if (value !== text.trim()) onEdit(value);
  };

  return (
    <motion.div
      className="user-turn"
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ type: "spring", stiffness: 380, damping: 32 }}
    >
      {editing ? (
        <div className="user-edit">
          <textarea
            ref={ref}
            rows={1}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") setEditing(false);
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                save();
              }
            }}
            aria-label="Edit message"
          />
          <div className="user-edit-actions">
            <button className="btn-quiet" onClick={() => setEditing(false)}>
              Cancel
            </button>
            <button className="btn-solid" onClick={save} disabled={!draft.trim() || !canEdit}>
              Send
            </button>
          </div>
        </div>
      ) : (
        <>
          <div className="user-msg">{text}</div>
          <div className="msg-actions user-actions">
            <CopyButton text={text} />
            {canEdit && (
              <button className="msg-action" onClick={start} aria-label="Edit" title="Edit">
                <Pencil size={14} />
              </button>
            )}
          </div>
        </>
      )}
    </motion.div>
  );
}
