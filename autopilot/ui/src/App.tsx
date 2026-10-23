import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from 'react';
import { useVirtualizer } from '@tanstack/react-virtual';
import {
  ArrowDown,
  ArrowUp,
  Check,
  ChevronDown,
  ChevronRight,
  Code2,
  Copy,
  Download,
  FileText,
  Folder,
  GitBranch,
  Menu,
  MessageSquare,
  Monitor,
  Moon,
  Orbit,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Settings2,
  ShieldCheck,
  Square,
  Sun,
  Terminal,
  X,
} from 'lucide-react';
import { api, getToken, setToken, stream } from './api';
import { Markdown } from './Markdown';
import {
  messageText,
  type Approval,
  type Config,
  type Detail,
  type Event,
  type Message,
  type Session,
} from './types';

function isLocalEndpoint(endpoint: string): boolean {
  try {
    return ['localhost', '127.0.0.1', '[::1]'].includes(
      new URL(endpoint).hostname,
    );
  } catch {
    return false;
  }
}

function IconButton({
  label,
  children,
  onClick,
  disabled = false,
}: {
  label: string;
  children: ReactNode;
  onClick: () => void;
  disabled?: boolean;
}) {
  return (
    <button
      className="icon"
      title={label}
      aria-label={label}
      onClick={onClick}
      disabled={disabled}
    >
      {children}
    </button>
  );
}
function ToolCard({
  call,
  result,
  duration,
}: {
  duration?: number;
  call: Extract<Message['content'][number], { type: 'tool_call' }>;
  result?: Extract<Message['content'][number], { type: 'tool_result' }>;
}) {
  const [open, setOpen] = useState(false);
  return (
    <div className={`tool-card ${result?.is_error ? 'tool-error' : ''}`}>
      <button
        className="tool-heading"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        {call.name === 'bash' ? <Terminal size={15} /> : <FileText size={15} />}
        <span>{call.name}</span>
        <small>
          {typeof call.arguments.path === 'string'
            ? call.arguments.path
            : typeof call.arguments.command === 'string'
              ? call.arguments.command
              : ''}
        </small>
        {duration !== undefined && (
          <span className="tool-duration">{Math.round(duration)} ms</span>
        )}
        <span className={`tool-state ${result?.is_error ? 'error' : ''}`}>
          {result ? (result.is_error ? 'Failed' : 'Complete') : 'Running'}
        </span>
        {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
      </button>
      {open && (
        <div className="tool-body">
          <span className="field-label">Input</span>
          <pre>{JSON.stringify(call.arguments, null, 2)}</pre>
          <span className="field-label">Output</span>
          <pre>{result?.content || 'Waiting for result…'}</pre>
        </div>
      )}
    </div>
  );
}
function Transcript({
  messages,
  events,
  active,
  onEdit,
  onRegenerate,
}: {
  messages: Message[];
  events: Event[];
  active: boolean;
  onEdit: (m: Message) => void;
  onRegenerate: (m: Message) => void;
}) {
  const scroller = useRef<HTMLDivElement>(null);
  const bottom = useRef(true);
  const rows = messages.filter(
    (m) => m.role === 'user' || m.role === 'assistant',
  );
  const virtual = useVirtualizer({
    count: rows.length,
    getScrollElement: () => scroller.current,
    estimateSize: () => 180,
    overscan: 6,
    getItemKey: (i) => rows[i].id,
  });
  const results = new Map<
    string,
    Extract<Message['content'][number], { type: 'tool_result' }>
  >();
  for (const message of messages)
    for (const block of message.content)
      if (block.type === 'tool_result') results.set(block.call_id, block);
  const thinkingByMessage = new Map<string, string>();
  const thinkingByRun = new Map<string, string>();
  for (const event of events) {
    if (event.payload.type === 'thinking_delta')
      thinkingByRun.set(
        event.run_id,
        (thinkingByRun.get(event.run_id) || '') + (event.payload.text || ''),
      );
    if (
      event.payload.type === 'message_committed' &&
      typeof event.payload.message === 'object' &&
      event.payload.message.role === 'assistant'
    ) {
      thinkingByMessage.set(
        event.payload.message.id,
        thinkingByRun.get(event.run_id) || '',
      );
      thinkingByRun.set(event.run_id, '');
    }
  }
  const latestRun = events.at(-1)?.run_id;
  const runEvents = events.filter((e) => e.run_id === latestRun);
  const lastCommit = runEvents.findLastIndex(
    (e) =>
      e.payload.type === 'message_committed' &&
      (e.payload.message as Message)?.role === 'assistant',
  );
  const pending = active ? runEvents.slice(lastCommit + 1) : [];
  const live = pending
    .filter((e) => e.payload.type === 'text_delta')
    .map((e) => e.payload.text || '')
    .join('');
  const thinking = pending
    .filter((e) => e.payload.type === 'thinking_delta')
    .map((e) => e.payload.text || '')
    .join('');
  const [copied, setCopied] = useState('');
  const scrollBottom = useCallback(() => {
    const node = scroller.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, []);
  useEffect(() => {
    if (bottom.current) requestAnimationFrame(scrollBottom);
  }, [messages, events, scrollBottom]);
  return (
    <div
      className="transcript"
      ref={scroller}
      onScroll={() => {
        const el = scroller.current!;
        bottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 140;
      }}
      data-testid="transcript"
    >
      <div className="conversation-inner">
        <div
          style={{
            height: virtual.getTotalSize(),
            position: 'relative',
            width: '100%',
          }}
        >
          {virtual.getVirtualItems().map((item) => {
            const message = rows[item.index];
            const tools = message.content.filter(
              (
                b,
              ): b is Extract<
                Message['content'][number],
                { type: 'tool_call' }
              > => b.type === 'tool_call',
            );
            return (
              <article
                key={message.id}
                data-index={item.index}
                ref={virtual.measureElement}
                className={`message ${message.role}`}
                style={{
                  position: 'absolute',
                  top: 0,
                  left: 0,
                  width: '100%',
                  transform: `translateY(${item.start}px)`,
                }}
              >
                <div
                  className={`avatar ${message.role === 'user' ? 'user-avatar' : ''}`}
                >
                  {message.role === 'user' ? 'Y' : <Orbit size={17} />}
                </div>
                <div className="message-content">
                  <div className="message-meta">
                    <strong>
                      {message.role === 'user' ? 'You' : 'Autopilot'}
                    </strong>
                    <time>
                      {new Date(message.created_at).toLocaleTimeString([], {
                        hour: '2-digit',
                        minute: '2-digit',
                      })}
                    </time>
                  </div>
                  <>
                    {thinkingByMessage.get(message.id) && (
                      <details className="thinking">
                        <summary>Thinking</summary>
                        <pre>{thinkingByMessage.get(message.id)}</pre>
                      </details>
                    )}
                  </>
                  <Markdown text={messageText(message)} />
                  {tools.map((call) => (
                    <ToolCard
                      key={call.call_id}
                      call={call}
                      result={results.get(call.call_id)}
                      duration={
                        events.findLast(
                          (e) =>
                            e.payload.type === 'tool_finished' &&
                            e.payload.call_id === call.call_id,
                        )?.payload.duration_ms
                      }
                    />
                  ))}
                  <div className="message-actions">
                    <IconButton
                      label="Copy message"
                      onClick={async () => {
                        try {
                          await navigator.clipboard.writeText(
                            messageText(message),
                          );
                          setCopied(message.id);
                          setTimeout(() => setCopied(''), 1500);
                        } catch {
                          setCopied('');
                        }
                      }}
                    >
                      {copied === message.id ? (
                        <Check size={14} />
                      ) : (
                        <Copy size={14} />
                      )}
                    </IconButton>
                    {message.role === 'user' ? (
                      <IconButton
                        label="Edit message and branch"
                        disabled={active}
                        onClick={() => onEdit(message)}
                      >
                        <Pencil size={14} />
                      </IconButton>
                    ) : (
                      <IconButton
                        label="Regenerate response"
                        disabled={active}
                        onClick={() => onRegenerate(message)}
                      >
                        <RefreshCw size={14} />
                      </IconButton>
                    )}
                  </div>
                </div>
              </article>
            );
          })}
        </div>
        {active && (
          <article className="message live-message">
            <div className="avatar">
              <Orbit size={17} />
            </div>
            <div className="message-content">
              <div className="message-meta">
                <strong>Autopilot</strong>
                <span className="stream-status">
                  <i />
                  Working
                </span>
              </div>
              {thinking && (
                <details className="thinking">
                  <summary>Thinking</summary>
                  <pre>{thinking}</pre>
                </details>
              )}
              {live ? (
                <Markdown text={live} />
              ) : (
                <span className="working-dots">
                  <i />
                  <i />
                  <i />
                </span>
              )}
            </div>
          </article>
        )}
      </div>
      {!bottom.current && (
        <button
          className="jump-bottom icon"
          title="Jump to latest"
          aria-label="Jump to latest"
          onClick={() => {
            bottom.current = true;
            scrollBottom();
          }}
        >
          <ArrowDown size={17} />
        </button>
      )}
    </div>
  );
}
export function App() {
  const [token, setTokenInput] = useState(getToken());
  const [connected, setConnected] = useState(false);
  const [config, setConfig] = useState<Config | null>(null);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [events, setEvents] = useState<Event[]>([]);
  const [messages, setMessages] = useState<Message[]>([]);
  const [run, setRun] = useState<string | null>(null);
  const [approval, setApproval] = useState<Approval | null>(null);
  const [prompt, setPrompt] = useState('');
  const [edit, setEdit] = useState<Message | null>(null);
  const [search, setSearch] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [sidebar, setSidebar] = useState(false);
  const [settings, setSettings] = useState(false);
  const [draft, setDraft] = useState<Config | null>(null);
  const [busy, setBusy] = useState(false);
  const [approving, setApproving] = useState(false);
  const [theme, setTheme] = useState(
    () => localStorage.getItem('autopilot.theme') || 'light',
  );
  const controller = useRef<AbortController | null>(null);
  const selectedRef = useRef<string | null>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const seen = useRef(new Set<string>());
  useEffect(() => {
    if (!settings) return;
    const before = document.activeElement as HTMLElement | null;
    const dialog = document.querySelector<HTMLElement>('.settings-dialog');
    dialog?.querySelector<HTMLElement>('select')?.focus();
    const trap = (e: KeyboardEvent) => {
      if (e.key !== 'Tab' || !dialog) return;
      const nodes = Array.from(
        dialog.querySelectorAll<HTMLElement>(
          'button:not(:disabled),input,select',
        ),
      );
      const first = nodes[0],
        last = nodes.at(-1);
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last?.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first?.focus();
      }
    };
    window.addEventListener('keydown', trap);
    return () => {
      window.removeEventListener('keydown', trap);
      before?.focus();
    };
  }, [settings]);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem('autopilot.theme', theme);
  }, [theme]);
  const refreshSessions = useCallback(
    async () => setSessions(await api<Session[]>('/sessions')),
    [],
  );
  const attach = useCallback(
    (rid: string, sid: string, existing: Event[] = []) => {
      controller.current?.abort();
      const abort = new AbortController();
      controller.current = abort;
      setRun(rid);
      if (
        existing.some(
          (e) => e.run_id === rid && e.payload.type === 'run_finished',
        )
      ) {
        setRun(null);
        return;
      }
      seen.current = new Set(existing.map((e) => e.event_id));
      let cursor = Math.max(
        0,
        ...existing.filter((e) => e.run_id === rid).map((e) => e.sequence),
      );
      let finished = false;
      const handle = (event: Event) => {
        cursor = Math.max(cursor, event.sequence);
        if (selectedRef.current !== sid || seen.current.has(event.event_id))
          return;
        seen.current.add(event.event_id);
        setEvents((prev) => [...prev, event]);
        const p = event.payload;
        if (p.type === 'message_committed' && typeof p.message === 'object')
          setMessages((prev) =>
            prev.some((m) => m.id === (p.message as Message).id)
              ? prev
              : [...prev, p.message as Message],
          );
        if (p.type === 'approval_requested')
          setApproval({
            call_id: p.call_id!,
            name: p.name!,
            arguments: p.arguments!,
            preview: p.preview!,
          });
        if (p.type === 'tool_started')
          setApproval((current) =>
            current?.call_id === p.call?.call_id ? null : current,
          );
        if (p.type === 'warning') setNotice(String(p.message));
        if (p.type === 'error') setError(String(p.message));
        if (p.type === 'run_finished') {
          finished = true;
          setRun(null);
          setApproval(null);
          void api<Detail>(`/sessions/${sid}`)
            .then((d) => {
              if (selectedRef.current === sid) {
                setDetail(d);
                setMessages(d.messages);
              }
            })
            .catch(() => setError('Could not refresh conversation history.'));
          void refreshSessions().catch(() => {});
        }
      };
      void (async () => {
        for (
          let attempt = 0;
          attempt < 3 && !finished && !abort.signal.aborted;
          attempt++
        ) {
          try {
            await stream(rid, handle, abort.signal, cursor);
            if (finished) break;
          } catch {
            if (abort.signal.aborted) return;
          }
          await new Promise((resolve) => setTimeout(resolve, 500));
        }
        if (!finished && !abort.signal.aborted && selectedRef.current === sid) {
          setError(
            'Connection interrupted. Reopen this conversation to reconnect.',
          );
        }
      })();
    },
    [refreshSessions],
  );
  const openSession = useCallback(
    async (sid: string) => {
      controller.current?.abort();
      selectedRef.current = sid;
      setSelected(sid);
      setSidebar(false);
      setRun(null);
      setApproval(null);
      setError('');
      setNotice('');
      setEdit(null);
      setPrompt('');
      const d = await api<Detail>(`/sessions/${sid}`);
      if (selectedRef.current !== sid) return;
      setDetail(d);
      setMessages(d.messages);
      setEvents(d.events);
      if (d.active_run) {
        setApproval(d.approvals[0] || null);
        attach(d.active_run, sid, d.events);
      }
    },
    [attach],
  );
  const connect = useCallback(
    async (value: string) => {
      try {
        setToken(value);
        const c = await api<Config>('/config');
        setConfig(c);
        setConnected(true);
        setError('');
        const list = await api<Session[]>('/sessions');
        setSessions(list);
        if (list[0]) await openSession(list[0].id);
      } catch (err) {
        setError((err as Error).message);
        setConnected(false);
      }
    },
    [openSession],
  );
  useEffect(() => {
    const hash = new URLSearchParams(window.location.hash.slice(1));
    const value = hash.get('token') || getToken();
    if (hash.has('token'))
      history.replaceState(null, '', window.location.pathname);
    if (value) {
      setTokenInput(value);
      void connect(value);
    }
    return () => controller.current?.abort();
  }, [connect]);
  const newChat = useCallback(() => {
    controller.current?.abort();
    selectedRef.current = null;
    setSelected(null);
    setDetail(null);
    setMessages([]);
    setEvents([]);
    setRun(null);
    setApproval(null);
    setError('');
    setNotice('');
    setEdit(null);
    setPrompt('');
    setSidebar(false);
    inputRef.current?.focus();
  }, []);
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === 'k') {
        e.preventDefault();
        document.getElementById('chat-search')?.focus();
      }
      if (
        (e.metaKey || e.ctrlKey) &&
        e.shiftKey &&
        e.key.toLowerCase() === 'o'
      ) {
        e.preventDefault();
        newChat();
      }
      if (e.key === 'Escape') {
        setSettings(false);
        setSidebar(false);
      }
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [newChat]);
  async function send(
    action: 'send' | 'edit' | 'regenerate' = 'send',
    message?: Message,
  ) {
    if (!config || busy || run) return;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      let sid = selected;
      if (!sid) {
        const created = await api<{ id: string }>('/sessions', {
          title: prompt.slice(0, 80) || 'New chat',
        });
        sid = created.id;
        selectedRef.current = sid;
        setSelected(sid);
      }
      const result = await api<{ run_id: string }>(`/sessions/${sid}/runs`, {
        text: prompt,
        provider: config.provider,
        model: config.model,
        base_url: config.base_url,
        action: edit ? 'edit' : action,
        message_id: edit?.id || message?.id,
      });
      const d = await api<Detail>(`/sessions/${sid}`);
      setDetail(d);
      setMessages(d.messages);
      setEvents(d.events);
      setPrompt('');
      setEdit(null);
      setApproval(d.approvals[0] || null);
      attach(result.run_id, sid, d.events);
      await refreshSessions();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function stop() {
    if (!run) return;
    try {
      await api(`/runs/${run}/stop`, {});
    } catch (err) {
      setError((err as Error).message);
    }
  }
  async function decide(approved: boolean) {
    if (!run || !approval) return;
    setApproving(true);
    try {
      await api(`/runs/${run}/approvals/${approval.call_id}`, { approved });
      setApproval(null);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setApproving(false);
    }
  }
  async function branch(head: string) {
    if (!selected) return;
    try {
      await api(`/sessions/${selected}/head`, { head_id: head });
      await openSession(selected);
    } catch (err) {
      setError((err as Error).message);
    }
  }
  const title =
    sessions.find((s) => s.id === selected)?.title || 'New conversation';
  const usage = events
    .filter((e) => e.payload.type === 'usage')
    .reduce(
      (a, e) => ({
        input: a.input + (e.payload.input_tokens || 0),
        output: a.output + (e.payload.output_tokens || 0),
        cost: a.cost + (e.payload.cost_usd || 0),
      }),
      { input: 0, output: 0, cost: 0 },
    );
  function download() {
    const blob = new Blob([JSON.stringify({ messages, events }, null, 2)], {
      type: 'application/json',
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'autopilot-conversation.json';
    a.click();
    URL.revokeObjectURL(url);
  }
  if (!connected)
    return (
      <main className="connect-screen">
        <form
          className="connect-form"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            void connect(token);
          }}
        >
          <div className="brand">
            <div className="brand-mark">
              <Orbit size={23} />
            </div>
            <span>Autopilot</span>
          </div>
          <label htmlFor="access-token">Local access token</label>
          <input
            id="access-token"
            type="password"
            autoComplete="off"
            value={token}
            onChange={(e) => setTokenInput(e.target.value)}
            autoFocus
          />
          {error && (
            <p role="alert" className="error-text">
              {error}
            </p>
          )}
          <button type="submit" className="primary">
            <ArrowUp size={16} />
            Connect
          </button>
        </form>
      </main>
    );
  return (
    <div className="app-shell">
      {sidebar && (
        <button
          className="sidebar-scrim"
          aria-label="Close sidebar"
          onClick={() => setSidebar(false)}
        />
      )}
      <aside className={`sidebar ${sidebar ? 'sidebar-open' : ''}`}>
        <div className="sidebar-top">
          <div className="brand">
            <div className="brand-mark">
              <Orbit size={21} />
            </div>
            <span>Autopilot</span>
            <span className="local-label">LOCAL</span>
          </div>
          <button className="new-chat" onClick={newChat}>
            <Plus size={17} />
            New conversation
          </button>
          <div className="search-box">
            <Search size={15} />
            <input
              id="chat-search"
              aria-label="Search conversations"
              placeholder="Search conversations"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
        </div>
        <div className="sidebar-section-label">
          CONVERSATIONS <span>{sessions.length}</span>
        </div>
        <nav className="chat-list" aria-label="Conversations">
          {sessions
            .filter((s) => s.title.toLowerCase().includes(search.toLowerCase()))
            .map((s) => (
              <button
                key={s.id}
                className={`chat-link ${selected === s.id ? 'selected' : ''}`}
                onClick={() =>
                  void openSession(s.id).catch((err) => setError(err.message))
                }
              >
                <MessageSquare size={15} />
                <span>{s.title}</span>
                {s.active_run && <i className="active-dot" />}
              </button>
            ))}
          {sessions.length === 0 && (
            <span className="sidebar-empty">No conversations yet</span>
          )}
        </nav>
        <div className="workspace">
          <Folder size={15} />
          <span title={config?.workspace}>
            {config?.workspace.split('/').filter(Boolean).at(-1) || 'Workspace'}
          </span>
          <span className="workspace-dot" />
        </div>
        <div className="sidebar-bottom">
          <button
            onClick={() => {
              setDraft(config);
              setSettings(true);
            }}
          >
            <Settings2 size={17} />
            Connection
          </button>
          <IconButton
            label={
              theme === 'light'
                ? 'Switch to dark theme'
                : 'Switch to light theme'
            }
            onClick={() => setTheme(theme === 'light' ? 'dark' : 'light')}
          >
            {theme === 'light' ? <Moon size={17} /> : <Sun size={17} />}
          </IconButton>
        </div>
      </aside>
      <main className="main">
        <header className="topbar">
          <div className="topbar-title">
            <span className="mobile-only">
              <IconButton label="Open sidebar" onClick={() => setSidebar(true)}>
                <Menu size={19} />
              </IconButton>
            </span>
            <span className="breadcrumb">Workspace</span>
            <ChevronRight size={13} />
            <h1 title={title}>{title}</h1>
          </div>
          <div className="topbar-actions">
            <span className="privacy-badge">
              <span />
              {isLocalEndpoint(config?.base_url || '')
                ? 'Local model'
                : 'API provider'}
            </span>
            <IconButton
              label="Export conversation"
              onClick={download}
              disabled={!messages.length}
            >
              <Download size={17} />
            </IconButton>
          </div>
        </header>
        <div className="conversation-toolbar">
          <button
            className="model-selector"
            onClick={() => {
              setDraft(config);
              setSettings(true);
            }}
          >
            <span className="model-icon">
              <Orbit size={15} />
            </span>
            <strong>{config?.model}</strong>
            <ChevronDown size={13} />
          </button>
          <div className="toolbar-right">
            {detail && detail.branches.length > 1 && (
              <label className="branch-picker">
                <GitBranch size={14} />
                <select
                  aria-label="Conversation branch"
                  disabled={!!run}
                  value={detail.head_id || ''}
                  onChange={(e) => void branch(e.target.value)}
                >
                  {detail.branches.map((b, i) => (
                    <option key={b.id} value={b.id}>
                      Branch {i + 1}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <span
              className="permission-indicator"
              title={`Permissions: ${config?.permissions}`}
            >
              <ShieldCheck size={14} />
              {config?.permissions === 'ask'
                ? 'Ask before changes'
                : config?.permissions.replace('_', ' ')}
            </span>
          </div>
        </div>
        {messages.length ? (
          <Transcript
            messages={messages}
            events={events}
            active={!!run}
            onEdit={(message) => {
              setEdit(message);
              setPrompt(messageText(message));
              inputRef.current?.focus();
            }}
            onRegenerate={(message) => void send('regenerate', message)}
          />
        ) : (
          <div className="empty-state">
            <div className="empty-mark">
              <Orbit size={32} />
            </div>
            <div className="empty-eyebrow">YOUR WORKSPACE, READY</div>
            <h2>What are we working on?</h2>
            <div className="empty-workspace">
              <Folder size={14} />
              {config?.workspace.split('/').filter(Boolean).at(-1)}
            </div>
            <div className="starters">
              {[
                {
                  icon: <Code2 size={17} />,
                  title: 'Explore this codebase',
                  prompt:
                    'Explore this codebase and summarize the architecture.',
                },
                {
                  icon: <Terminal size={17} />,
                  title: 'Build something',
                  prompt:
                    'Inspect this workspace and help me plan a small improvement.',
                },
                {
                  icon: <FileText size={17} />,
                  title: 'Review a file',
                  prompt:
                    'List the files in this workspace so I can choose one to review.',
                },
              ].map((s) => (
                <button
                  key={s.title}
                  onClick={() => {
                    setPrompt(s.prompt);
                    inputRef.current?.focus();
                  }}
                >
                  {s.icon}
                  <span>{s.title}</span>
                  <ChevronRight size={14} />
                </button>
              ))}
            </div>
          </div>
        )}
        <div className="composer-area">
          {error && (
            <div className="banner error-banner" role="alert">
              <span>{error}</span>
              <IconButton label="Dismiss error" onClick={() => setError('')}>
                <X size={14} />
              </IconButton>
            </div>
          )}
          {notice && (
            <div className="banner notice-banner">
              <ShieldCheck size={14} />
              <span>{notice}</span>
              <IconButton label="Dismiss notice" onClick={() => setNotice('')}>
                <X size={14} />
              </IconButton>
            </div>
          )}
          {approval && (
            <section
              className="approval-panel"
              role="dialog"
              aria-modal="false"
              aria-label="Tool approval"
            >
              <div className="approval-heading">
                <ShieldCheck size={17} />
                <strong>Approve {approval.name}</strong>
                <span>Permission required</span>
              </div>
              <pre>{approval.preview}</pre>
              <div className="approval-actions">
                <button
                  className="secondary"
                  disabled={approving}
                  onClick={() => void decide(false)}
                >
                  <X size={15} />
                  Deny
                </button>
                <button
                  className="primary"
                  disabled={approving}
                  onClick={() => void decide(true)}
                >
                  <Check size={15} />
                  Approve action
                </button>
              </div>
            </section>
          )}
          {edit && (
            <div className="edit-banner">
              <GitBranch size={14} />
              <span>Edit message</span>
              <IconButton
                label="Cancel edit"
                onClick={() => {
                  setEdit(null);
                  setPrompt('');
                }}
              >
                <X size={14} />
              </IconButton>
            </div>
          )}
          <form
            className={`composer ${run ? 'composer-running' : ''}`}
            onSubmit={(e) => {
              e.preventDefault();
              void send();
            }}
          >
            <textarea
              ref={inputRef}
              aria-label="Message Autopilot"
              placeholder="Message Autopilot…"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              rows={2}
              disabled={!!run}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault();
                  if (prompt.trim() && !run) void send();
                }
              }}
            />
            <div className="composer-bottom">
              <div className="composer-context">
                <Folder size={14} />
                <span>
                  {config?.workspace.split('/').filter(Boolean).at(-1)}
                </span>
              </div>
              {run ? (
                <button
                  type="button"
                  className="send-button stop-button"
                  title="Stop response"
                  aria-label="Stop response"
                  onClick={() => void stop()}
                >
                  <Square size={14} fill="currentColor" />
                </button>
              ) : (
                <button
                  className="send-button"
                  title={edit ? 'Send edited message' : 'Send message'}
                  aria-label={edit ? 'Send edited message' : 'Send message'}
                  disabled={!prompt.trim() || busy}
                >
                  <ArrowUp size={18} />
                </button>
              )}
            </div>
          </form>
          <footer className="statusbar">
            <span>
              <i className={run ? 'status-working' : ''} />
              {run ? (approval ? 'Awaiting approval' : 'Working') : 'Ready'}
              <span className="status-separator">·</span>
              {config?.provider}
            </span>
            <span>
              {(usage.input + usage.output).toLocaleString()} tokens
              {usage.cost > 0 && ` · $${usage.cost.toFixed(4)}`}
            </span>
          </footer>
        </div>
      </main>
      {settings && (
        <div className="modal-backdrop" onClick={() => setSettings(false)}>
          <section
            className="settings-dialog"
            role="dialog"
            aria-modal="true"
            aria-label="Model connection"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="dialog-heading">
              <div>
                <span className="field-label">WORKSPACE CONNECTION</span>
                <h2>Model & provider</h2>
              </div>
              <IconButton
                label="Close connection settings"
                onClick={() => setSettings(false)}
              >
                <X size={18} />
              </IconButton>
            </div>
            <label>
              Provider
              <select
                value={draft?.provider}
                onChange={(e) =>
                  setDraft((c) =>
                    c
                      ? {
                          ...c,
                          provider: e.target.value,
                          base_url:
                            {
                              ollama: 'http://127.0.0.1:11434',
                              openai: 'http://127.0.0.1:1234/v1',
                              anthropic: 'https://api.anthropic.com/v1',
                            }[e.target.value] || '',
                        }
                      : c,
                  )
                }
              >
                <option value="ollama">Ollama</option>
                <option value="openai">OpenAI compatible</option>
                <option value="anthropic">Anthropic</option>
              </select>
            </label>
            <label>
              Model
              <input
                value={draft?.model}
                onChange={(e) =>
                  setDraft((c) => (c ? { ...c, model: e.target.value } : c))
                }
              />
            </label>
            <label>
              API endpoint
              <input
                type="url"
                value={draft?.base_url}
                onChange={(e) =>
                  setDraft((c) => (c ? { ...c, base_url: e.target.value } : c))
                }
              />
            </label>
            <div className="connection-meta">
              <ShieldCheck size={15} />
              <span>{draft?.permissions} permissions</span>
              <Monitor size={15} />
              <span>127.0.0.1</span>
            </div>
            <button
              className="primary"
              disabled={
                !draft?.model.trim() ||
                !/^https?:\/\//.test(draft?.base_url || '')
              }
              onClick={() => {
                setConfig(draft);
                setSettings(false);
              }}
            >
              <Check size={16} />
              Done
            </button>
          </section>
        </div>
      )}
    </div>
  );
}
