import { AnimatePresence, motion } from "motion/react";
import { Pencil, Plus, Search, Trash2, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { Session } from "../types";

interface Props {
  sessions: Session[] | null;
  activeId: string | null;
  userId: string;
  online: boolean | null;
  open: boolean;
  onClose(): void;
  onNew(): void;
  onOpen(id: string): void;
  onRename(id: string, title: string): void;
  onDelete(id: string): void;
  onUserId(id: string): void;
}

export default function Sidebar(props: Props) {
  const { sessions, activeId, open, onClose } = props;
  const [query, setQuery] = useState("");
  const needle = query.trim().toLowerCase();
  const shown = needle ? sessions?.filter((s) => s.title.toLowerCase().includes(needle)) : sessions;

  return (
    <>
      <AnimatePresence>
        {open && (
          <motion.div
            className="backdrop only-mobile"
            onClick={onClose}
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
          />
        )}
      </AnimatePresence>

      <aside className={`sidebar ${open ? "is-open" : ""}`}>
        <div className="sidebar-head">
          <span className="wordmark">Autopilot</span>
          <button className="icon-btn only-mobile" onClick={onClose} aria-label="Close menu">
            <X size={16} />
          </button>
        </div>

        <button className="nav-item new-chat" onClick={props.onNew}>
          <span className="new-chat-icon">
            <Plus size={14} strokeWidth={2.5} />
          </span>
          New chat
        </button>

        <label className="search">
          <Search size={14} />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => e.key === "Escape" && setQuery("")}
            placeholder="Search chats"
            aria-label="Search chats"
            spellCheck={false}
          />
          {query && (
            <button className="search-clear" onClick={() => setQuery("")} aria-label="Clear search">
              <X size={12} />
            </button>
          )}
        </label>

        <div className="sidebar-label">{needle ? "Results" : "Recents"}</div>

        <nav className="session-list" aria-label="Conversations">
          {shown == null ? (
            Array.from({ length: 5 }, (_, i) => (
              <div key={i} className="session-skeleton shimmer" style={{ width: `${82 - i * 9}%` }} />
            ))
          ) : shown.length === 0 ? (
            <p className="session-empty">{needle ? "No matching chats" : "No conversations yet"}</p>
          ) : (
            <AnimatePresence initial={false}>
              {shown.map((s) => (
                <SessionRow
                  key={s.id}
                  session={s}
                  active={s.id === activeId}
                  onOpen={() => props.onOpen(s.id)}
                  onRename={(title) => props.onRename(s.id, title)}
                  onDelete={() => props.onDelete(s.id)}
                />
              ))}
            </AnimatePresence>
          )}
        </nav>

        <Footer userId={props.userId} online={props.online} onUserId={props.onUserId} />
      </aside>
    </>
  );
}

function SessionRow(props: {
  session: Session;
  active: boolean;
  onOpen(): void;
  onRename(title: string): void;
  onDelete(): void;
}) {
  const [confirming, setConfirming] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const [draft, setDraft] = useState(props.session.title);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!confirming) return;
    const timer = setTimeout(() => setConfirming(false), 3000);
    return () => clearTimeout(timer);
  }, [confirming]);

  useEffect(() => {
    if (renaming) input.current?.select();
  }, [renaming]);

  const startRename = () => {
    setDraft(props.session.title);
    setRenaming(true);
  };

  const commit = () => {
    const title = draft.trim();
    setRenaming(false);
    if (title && title !== props.session.title) props.onRename(title);
  };

  return (
    <motion.div
      layout="position"
      className={`session ${props.active ? "is-active" : ""} ${renaming ? "is-renaming" : ""}`}
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0, height: 0, transition: { duration: 0.2 } }}
    >
      {props.active && (
        <motion.span
          layoutId="session-active"
          className="session-highlight"
          transition={{ type: "spring", stiffness: 500, damping: 40 }}
        />
      )}
      {renaming ? (
        <input
          ref={input}
          className="session-rename"
          value={draft}
          maxLength={200}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === "Enter") commit();
            if (e.key === "Escape") setRenaming(false);
          }}
          aria-label="Chat name"
        />
      ) : (
        <button
          className="session-main"
          onClick={props.onOpen}
          onDoubleClick={startRename}
          title={props.session.title}
        >
          {props.session.title}
        </button>
      )}
      {!renaming &&
        (confirming ? (
          <button className="session-confirm" onClick={props.onDelete}>
            Delete
          </button>
        ) : (
          <span className="session-tools">
            <button className="session-tool" onClick={startRename} aria-label={`Rename ${props.session.title}`} title="Rename">
              <Pencil size={13} />
            </button>
            <button
              className="session-tool"
              onClick={() => setConfirming(true)}
              aria-label={`Delete ${props.session.title}`}
              title="Delete"
            >
              <Trash2 size={13} />
            </button>
          </span>
        ))}
    </motion.div>
  );
}

function Footer(props: { userId: string; online: boolean | null; onUserId(id: string): void }) {
  const [draft, setDraft] = useState(props.userId);
  useEffect(() => setDraft(props.userId), [props.userId]);

  const commit = () => {
    const value = draft.trim();
    if (value && value !== props.userId) props.onUserId(value);
    else setDraft(props.userId);
  };

  const dot = props.online === null ? "dot-idle" : props.online ? "dot-ok" : "dot-bad";
  const status = props.online === null ? "Checking API" : props.online ? "API connected" : "API offline";

  return (
    <div className="sidebar-foot">
      <span className={`dot ${dot}`} title={status} aria-label={status} />
      <input
        className="user-input"
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
        aria-label="User id"
        spellCheck={false}
      />
    </div>
  );
}
