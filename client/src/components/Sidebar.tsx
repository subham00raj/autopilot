import { AnimatePresence, motion } from "motion/react";
import { PanelLeftClose, PanelLeftOpen, Pencil, Plus, Search, Trash2, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { Session } from "../types";

interface Props {
  sessions: Session[] | null;
  activeId: string | null;
  userId: string;
  online: boolean | null;
  /** Mobile: the drawer is showing. */
  open: boolean;
  /** Desktop: shrunk to a rail of icons. */
  collapsed: boolean;
  onToggleCollapsed(): void;
  onClose(): void;
  onNew(): void;
  onOpen(id: string): void;
  onRename(id: string, title: string): void;
  onDelete(id: string): void;
  onUserId(id: string): void;
}

const DAY = 86_400_000;
const MOBILE = "(max-width: 860px)";

/** On phones the sidebar is a drawer, never a rail. */
function useIsMobile(): boolean {
  const [mobile, setMobile] = useState(() => window.matchMedia(MOBILE).matches);
  useEffect(() => {
    const query = window.matchMedia(MOBILE);
    const update = () => setMobile(query.matches);
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);
  return mobile;
}

/** Sessions (newest first) split into Today / Yesterday / … by last activity. */
function groupByDate(sessions: Session[]): { label: string; items: Session[] }[] {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const t0 = today.getTime();
  const buckets: { label: string; from: number }[] = [
    { label: "Today", from: t0 },
    { label: "Yesterday", from: t0 - DAY },
    { label: "Previous 7 days", from: t0 - 7 * DAY },
    { label: "Previous 30 days", from: t0 - 30 * DAY },
    { label: "Older", from: -Infinity },
  ];
  const groups = buckets.map((b) => ({ label: b.label, items: [] as Session[] }));
  for (const s of sessions) {
    const t = new Date(s.updated_at).getTime();
    groups[buckets.findIndex((b) => t >= b.from)].items.push(s);
  }
  return groups.filter((g) => g.items.length > 0);
}

function initials(id: string): string {
  const words = id.replace(/[@._-]+/g, " ").trim().split(/\s+/);
  const letters = words.length > 1 ? words[0][0] + words[1][0] : id.slice(0, 2);
  return letters.toUpperCase() || "?";
}

export default function Sidebar(props: Props) {
  const { sessions, activeId, open, onClose } = props;
  const isMobile = useIsMobile();
  const collapsed = props.collapsed && !isMobile;
  const [query, setQuery] = useState("");
  const search = useRef<HTMLInputElement>(null);
  const needle = query.trim().toLowerCase();
  const shown = needle ? sessions?.filter((s) => s.title.toLowerCase().includes(needle)) : sessions;
  const groups = shown ? (needle ? [{ label: "Results", items: shown }] : groupByDate(shown)) : null;

  // From the rail, "search" opens the sidebar and puts the cursor in the box
  // once it exists.
  const focusSearch = useRef(false);
  const openSearch = () => {
    focusSearch.current = true;
    props.onToggleCollapsed();
  };
  useEffect(() => {
    if (!collapsed && focusSearch.current) {
      focusSearch.current = false;
      search.current?.focus();
    }
  }, [collapsed]);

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

      <aside className={`sidebar ${open ? "is-open" : ""} ${collapsed ? "is-collapsed" : ""}`}>
        <div className="sidebar-head">
          <span className="wordmark">Autopilot</span>
          <button
            className="icon-btn only-desktop"
            onClick={props.onToggleCollapsed}
            aria-label={collapsed ? "Open sidebar" : "Close sidebar"}
            title={collapsed ? "Open sidebar" : "Close sidebar"}
          >
            {collapsed ? <PanelLeftOpen size={18} /> : <PanelLeftClose size={18} />}
          </button>
          <button className="icon-btn only-mobile" onClick={onClose} aria-label="Close menu">
            <X size={16} />
          </button>
        </div>

        <button className="new-chat" onClick={props.onNew} title="New chat">
          <span className="new-chat-icon">
            <Plus size={15} strokeWidth={2.5} />
          </span>
          <span className="sidebar-text">New chat</span>
        </button>

        {collapsed ? (
          <button className="rail-btn" onClick={openSearch} aria-label="Search chats" title="Search chats">
            <Search size={17} />
          </button>
        ) : (
          <label className="search">
            <Search size={15} />
            <input
              ref={search}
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
        )}

        <nav className="session-list" aria-label="Conversations">
          {groups == null ? (
            <>
              <div className="sidebar-label">Recents</div>
              {Array.from({ length: 5 }, (_, i) => (
                <div key={i} className="session-skeleton shimmer" style={{ width: `${82 - i * 9}%` }} />
              ))}
            </>
          ) : groups.length === 0 ? (
            <p className="session-empty">{needle ? "No matching chats" : "No conversations yet"}</p>
          ) : (
            groups.map((group) => (
              <section key={group.label} className="session-group">
                <div className="sidebar-label">{group.label}</div>
                <AnimatePresence initial={false}>
                  {group.items.map((s) => (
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
              </section>
            ))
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
          aria-current={props.active ? "page" : undefined}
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
      <span className="avatar" title={`${props.userId} · ${status}`}>
        {initials(props.userId)}
        <span className={`avatar-dot ${dot}`} aria-label={status} />
      </span>
      <div className="foot-text sidebar-text">
        <input
          className="user-input"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
          aria-label="User id"
          title="User id (click to change)"
          spellCheck={false}
        />
        <span className="foot-status">{status}</span>
      </div>
    </div>
  );
}
