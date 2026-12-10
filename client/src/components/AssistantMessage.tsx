import { AnimatePresence, motion } from "motion/react";
import { AlertCircle, RotateCcw, WifiOff } from "lucide-react";
import type { ApprovalDecision, AssistantTurn } from "../types";
import ActivityBlock from "./ActivityBlock";
import ApprovalCard from "./ApprovalCard";
import CopyButton from "./CopyButton";
import MarkdownView from "./MarkdownView";

interface Props {
  turn: AssistantTurn;
  /** Only the latest reply can be regenerated, and not while one is running. */
  canRegenerate: boolean;
  onRegenerate(): void;
  onDecide(approvalId: string, decision: ApprovalDecision): Promise<void>;
  /** Sends a choice made in a component; absent when its choosers are locked. */
  onAsk?(text: string): void;
}

export default function AssistantMessage({ turn, canRegenerate, onRegenerate, onDecide, onAsk }: Props) {
  const { parts } = turn;
  const lastText = parts.findLastIndex((p) => p.kind === "text");

  return (
    <motion.div
      className={`assistant-msg ${turn.streaming ? "is-streaming" : ""}`}
      initial={{ opacity: 0, y: 16 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ type: "spring", stiffness: 320, damping: 30 }}
    >
      <div className="assistant-body">
        {/* Waiting for the first thought: an empty, working line. */}
        <AnimatePresence initial={false}>
          {turn.streaming && parts.length === 0 && (
            <motion.div key="waiting" initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }} exit={{ opacity: 0, height: 0 }}>
              <ActivityBlock activity={[]} active startedAt={turn.startedAt} />
            </motion.div>
          )}
        </AnimatePresence>

        {/* The reply in the order it happened: each group of steps is its own
            line, with the text written in between. */}
        {parts.map((part, i) => {
          if (part.kind === "text") {
            const live = turn.streaming && i === parts.length - 1;
            return (
              <div key={`t${i}`} className={`md ${live ? "is-live" : ""}`}>
                <MarkdownView text={part.text} onAsk={i === lastText ? onAsk : undefined} />
              </div>
            );
          }
          const running = part.items.some((a) => a.kind === "tool" && !a.step.done);
          const open = turn.streaming && i === parts.length - 1 && part.endedAt === undefined;
          const waiting = part.items.flatMap((a) =>
            a.kind === "tool" && a.step.approval?.state === "pending" ? [a.step] : [],
          );
          return (
            <div key={`s${i}`}>
              <motion.div initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }}>
                <ActivityBlock
                  activity={part.items}
                  active={turn.streaming && (open || running)}
                  startedAt={part.startedAt}
                  thinkMs={
                    part.endedAt !== undefined && part.startedAt !== undefined
                      ? part.endedAt - part.startedAt
                      : undefined
                  }
                />
              </motion.div>
              <AnimatePresence initial={false}>
                {waiting.map((step) => (
                  <ApprovalCard key={step.approval!.id} step={step} onDecide={onDecide} />
                ))}
              </AnimatePresence>
            </div>
          );
        })}

        <AnimatePresence initial={false}>
          {turn.reconnecting && (
            <motion.div
              className="msg-reconnecting"
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: "auto" }}
              exit={{ opacity: 0, height: 0 }}
            >
              <WifiOff size={14} />
              <span className="shimmer-text">Connection lost. Reconnecting…</span>
            </motion.div>
          )}
        </AnimatePresence>

        {turn.error && (
          <motion.div className="msg-error" initial={{ opacity: 0, x: -6 }} animate={{ opacity: 1, x: 0 }}>
            <AlertCircle size={15} />
            {turn.error}
          </motion.div>
        )}

        {!turn.streaming && (turn.text || canRegenerate) && (
          <motion.div className="msg-actions" initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
            {turn.text && <CopyButton text={turn.text} />}
            {canRegenerate && (
              <button className="msg-action" onClick={onRegenerate} aria-label="Regenerate" title="Regenerate">
                <RotateCcw size={14} />
              </button>
            )}
          </motion.div>
        )}
      </div>
    </motion.div>
  );
}
