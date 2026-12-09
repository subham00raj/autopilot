import { motion } from "motion/react";
import { ShieldAlert } from "lucide-react";
import { useState } from "react";
import { prettyJson, prettyToolName, toolServer } from "../turns";
import type { ApprovalDecision, Step } from "../types";

interface Props {
  step: Step;
  /** Rejects when the decision could not be sent; the card can then be used again. */
  onDecide(approvalId: string, decision: ApprovalDecision): Promise<void>;
}

/**
 * Asks the user whether a tool that changes data may run. Stays until the
 * server reports the outcome (approval_result), so a reload shows it again.
 */
export default function ApprovalCard({ step, onDecide }: Props) {
  const [sending, setSending] = useState<ApprovalDecision | null>(null);
  const approval = step.approval!;
  const server = toolServer(step.name);

  const decide = async (decision: ApprovalDecision) => {
    setSending(decision);
    try {
      await onDecide(approval.id, decision);
    } catch {
      setSending(null);
    }
  };

  return (
    <motion.div
      className="approval"
      role="alertdialog"
      aria-label={`Allow ${prettyToolName(step.name)}?`}
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, height: 0, marginTop: 0, marginBottom: 0 }}
      transition={{ duration: 0.2 }}
    >
      <div className="approval-head">
        <ShieldAlert size={16} className="approval-icon" />
        <span>
          Allow <strong>{prettyToolName(step.name)}</strong>?
        </span>
        {server && <span className="approval-server">{server}</span>}
      </div>
      <p className="approval-note">This action can change data. Check what it will do before allowing it.</p>
      <pre className="approval-args">{prettyJson(approval.args) || "No input"}</pre>
      <div className="approval-actions">
        <button className="approval-btn" disabled={sending !== null} onClick={() => decide("deny")}>
          {sending === "deny" ? "Denying…" : "Deny"}
        </button>
        <span className="approval-spacer" />
        <button className="approval-btn" disabled={sending !== null} onClick={() => decide("always")}>
          {sending === "always" ? "Allowing…" : "Always allow in this chat"}
        </button>
        <button
          className="approval-btn is-primary"
          disabled={sending !== null}
          onClick={() => decide("approve")}
          autoFocus
        >
          {sending === "approve" ? "Allowing…" : "Allow once"}
        </button>
      </div>
    </motion.div>
  );
}
