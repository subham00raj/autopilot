import { motion } from "motion/react";
import { useEffect, useRef } from "react";
import type { ApprovalDecision, Turn } from "../types";
import AssistantMessage from "./AssistantMessage";
import UserMessage from "./UserMessage";

interface Props {
  turns: Turn[];
  loading: boolean;
  /** A reply is running: editing and regenerating wait for it. */
  busy: boolean;
  onEdit(userTurn: number, text: string): void;
  onRegenerate(): void;
  onDecide(approvalId: string, decision: ApprovalDecision): Promise<void>;
  onAsk(text: string): void;
}

export default function Conversation({ turns, loading, busy, onEdit, onRegenerate, onDecide, onAsk }: Props) {
  const scroller = useRef<HTMLDivElement>(null);
  const stick = useRef(true);

  // Follow the reply as it streams, unless the user scrolled up to read.
  useEffect(() => {
    const el = scroller.current;
    if (el && stick.current) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  }, [turns]);

  const onScroll = () => {
    const el = scroller.current;
    if (el) stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 120;
  };

  return (
    <motion.div
      className="conversation"
      ref={scroller}
      onScroll={onScroll}
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0, transition: { duration: 0.15 } }}
    >
      <div className="thread">
        {loading ? (
          <Skeleton />
        ) : (
          (() => {
            let userIndex = -1;
            const lastAssistant = turns.findLastIndex((t) => t.kind === "assistant");
            return turns.map((turn, i) => {
              if (turn.kind === "user") {
                const index = ++userIndex;
                return (
                  <UserMessage
                    key={turn.key}
                    text={turn.text}
                    canEdit={!busy}
                    onEdit={(text) => onEdit(index, text)}
                  />
                );
              }
              return (
                <AssistantMessage
                  key={turn.key}
                  turn={turn}
                  canRegenerate={i === lastAssistant && !busy && userIndex >= 0}
                  onRegenerate={onRegenerate}
                  onDecide={onDecide}
                  onAsk={i === lastAssistant && !busy ? onAsk : undefined}
                />
              );
            });
          })()
        )}
      </div>
    </motion.div>
  );
}

function Skeleton() {
  return (
    <div className="skeleton" aria-label="Loading conversation">
      <div className="sk sk-user shimmer" />
      <div className="sk sk-line shimmer" style={{ width: "92%" }} />
      <div className="sk sk-line shimmer" style={{ width: "78%" }} />
      <div className="sk sk-line shimmer" style={{ width: "54%" }} />
      <div className="sk sk-user shimmer" style={{ width: "34%" }} />
      <div className="sk sk-line shimmer" style={{ width: "84%" }} />
      <div className="sk sk-line shimmer" style={{ width: "61%" }} />
    </div>
  );
}
