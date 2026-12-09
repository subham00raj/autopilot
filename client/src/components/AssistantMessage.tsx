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
  const waiting = turn.activity.flatMap((a) =>
    a.kind === "tool" && a.step.approval?.state === "pending" ? [a.step] : [],
  );
  const toolRunning = turn.activity.some((a) => a.kind === "tool" && !a.step.done);
  const active = turn.streaming && (turn.thinkMs === undefined || toolRunning);
  const showActivity = turn.activity.length > 0 || active;

  return (
    <motion.div
      className={`assistant-msg ${turn.streaming ? "is-streaming" : ""}`}
      initial={{ opacity: 0, y: 16 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ type: "spring", stiffness: 320, damping: 30 }}
    >
      <div className="assistant-body">
        <AnimatePresence initial={false}>
          {showActivity && (
            <motion.div
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: "auto" }}
              exit={{ opacity: 0, height: 0 }}
            >
              <ActivityBlock
                activity={turn.activity}
                active={active}
                startedAt={turn.startedAt}
                thinkMs={turn.thinkMs}
              />
            </motion.div>
          )}
        </AnimatePresence>

        <AnimatePresence initial={false}>
          {waiting.map((step) => (
            <ApprovalCard key={step.approval!.id} step={step} onDecide={onDecide} />
          ))}
        </AnimatePresence>

        {turn.text && (
          <div className="md">
            <MarkdownView text={turn.text} onAsk={onAsk} />
          </div>
        )}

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
