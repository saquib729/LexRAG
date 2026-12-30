import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { useCompactLayout, useVisualViewport } from "./useViewport";
import "./App.css";
import { ACT_CATEGORIES, ACT_COUNT } from "./corpus";
import { initialSteps, updateSteps } from "./searchProgress";
import { supabase, useAuth } from "./auth";
import { AuthCard, ChangePassword, RecoveryScreen, RequestReset } from "./PasswordForms";

const apiUrl = (import.meta.env.VITE_API_URL || "").replace(/\/$/, "");
const release = import.meta.env.VITE_RELEASE_MODE;
const demo = release === "demo";
const examples = [
  "Explain the essentials of a valid contract under Indian law.",
  "What are the remedies for breach of contract?",
];

async function apiFetch(path, options = {}) {
  const {
    data: { session },
  } = await supabase.auth.getSession();
  if (!session?.access_token)
    throw new Error("Your session has expired. Please log in again.");
  const response = await fetch(`${apiUrl}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${session.access_token}`,
      ...options.headers,
    },
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      detail = (await response.json()).detail || detail;
    } catch {
      /* status text */
    }
    if (response.status === 401) throw new Error("Your session has expired. Please log in again.");
    throw new Error(typeof detail === "string" && detail ? detail : "Request failed. Please retry.");
  }
  return response;
}

function AuthScreen({ success }) {
  const [mode, setMode] = useState("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [showSuccess, setShowSuccess] = useState(true);

  function switchMode(next) {
    setPassword("");
    setError("");
    setNotice("");
    setShowSuccess(false);
    setMode(next);
  }

  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    setShowSuccess(false);
    try {
      const result =
        mode === "login"
          ? await supabase.auth.signInWithPassword({ email, password })
          : await supabase.auth.signUp({
              email, password, options: { emailRedirectTo: window.location.origin },
            });
      if (result.error) setError(result.error.message);
      else if (mode === "signup" && !result.data.session)
        setNotice("Check your email to confirm your account, then log in.");
    } catch {
      setError("Could not connect. Check your connection and try again.");
    } finally {
      setBusy(false);
    }
  }

  async function signInWithGoogle() {
    setBusy(true);
    setShowSuccess(false);
    setError("");
    setNotice("");
    try {
      const { error } = await supabase.auth.signInWithOAuth({
        provider: "google",
        options: { redirectTo: window.location.origin },
      });
      if (error) throw error;
    } catch {
      setError("Could not start Google sign-in. Please try again.");
      setBusy(false);
    }
  }

  if (mode === "forgot") {
    return (
      <AuthCard title="Forgot Password?" copy="Enter your email to request a password reset link.">
        <RequestReset email={email} onBack={() => switchMode("login")} />
      </AuthCard>
    );
  }

  return (
    <AuthCard
      title={mode === "login" ? "Welcome back" : "Create your account"}
      copy={release
        ? "Invitation only · 18+ · Professional research. Supabase handles sign-in. Chats are saved and Gemini processes questions and context. Human review is possible. Never enter personal or confidential case details."
        : "Your intelligent legal research companion."}
    >
      <form onSubmit={submit}>
        <label>
          Email
          <input
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
            autoComplete="email"
          />
        </label>
        <label>
          Password
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            minLength={mode === "signup" ? 8 : undefined}
            autoComplete={
              mode === "login" ? "current-password" : "new-password"
            }
          />
        </label>
        {mode === "login" && (
          <button
            type="button"
            className="switch-button forgot-button"
            disabled={busy}
            onClick={() => switchMode("forgot")}
          >
            Forgot Password?
          </button>
        )}
        {error && <p className="form-error" role="alert">{error}</p>}
        {showSuccess && success && <p className="form-notice" role="status">{success}</p>}
        {notice && <p className="form-notice" role="status">{notice}</p>}
        <button className="primary-button" disabled={busy}>
          {busy ? "Please wait…" : mode === "login" ? "Log in" : "Sign up"}
        </button>
      </form>

      <button
        type="button"
        className="switch-button"
        onClick={signInWithGoogle}
        disabled={busy}
      >
        Continue with Google
      </button>

      <button
        className="switch-button"
        disabled={busy}
        onClick={() => switchMode(mode === "login" ? "signup" : "login")}
      >
        {mode === "login"
          ? "New to LexRAG? Create an account"
          : "Already have an account? Log in"}
      </button>
    </AuthCard>
  );
}

function Thinking({ items, streaming }) {
  const [open, setOpen] = useState(streaming);
  const [previousStreaming, setPreviousStreaming] = useState(streaming);
  if (streaming !== previousStreaming) {
    setPreviousStreaming(streaming);
    if (streaming) setOpen(true);
  }
  if (!items.length) return null;
  return (
    <div className="thinking-block">
      <button
        className="thinking-toggle"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
      >
        <span className={streaming ? "thinking-dot active" : "thinking-dot"} />
        <span>{streaming ? "Researching…" : "Search details"}</span>
        <span className={open ? "chevron open" : "chevron"} aria-hidden="true" />
      </button>
      {open && (
        <div className="thinking-list">
          {items.map((item, index) => {
            const status = !streaming && ["pending", "running"].includes(item.status)
              ? "interrupted" : item.status;
            return (
            <div className="thinking-item" key={item.id || item.phase || index}>
              <span
                className={`step-icon ${status}`}
                role="img"
                aria-label={status}
              />
              <div>
                <strong>{item.label}{status === "interrupted" ? " (interrupted)" : ""}</strong>
                {item.args && <code>{JSON.stringify(item.args)}</code>}
              </div>
            </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

function cleanMarkdown(text) {
  return text
    .replace(/^#{1,6}\s+/gm, "")              // Remove headings
    .replace(/\*\*(.*?)\*\*/g, "$1")          // Remove bold **
    .replace(/__(.*?)__/g, "$1")              // Remove bold __
    .replace(/\*(.*?)\*/g, "$1")              // Remove italic *
    .replace(/_(.*?)_/g, "$1")                // Remove italic _
    .replace(/~~(.*?)~~/g, "$1")              // Remove strikethrough
    .replace(/`([^`]+)`/g, "$1")              // Remove inline code
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1"); // Keep link text
}

function renderInlineMarkdown(text, keyPrefix) {
  const tokenPattern = /(`[^`]+`|\*\*[^*]+\*\*|__[^_]+__|~~[^~]+~~|\*[^*]+\*|_[^_]+_|\[[^\]]+\]\([^\s)]+\))/g;
  const parts = text.split(tokenPattern);
  return parts.map((part, index) => {
    const key = `${keyPrefix}-${index}`;
    if (part.startsWith("`") && part.endsWith("`"))
      return <code key={key}>{part.slice(1, -1)}</code>;
    if ((part.startsWith("**") && part.endsWith("**")) ||
        (part.startsWith("__") && part.endsWith("__")))
      return <strong key={key}>{part.slice(2, -2)}</strong>;
    if ((part.startsWith("~~") && part.endsWith("~~")))
      return <del key={key}>{part.slice(2, -2)}</del>;
    if ((part.startsWith("*") && part.endsWith("*")) ||
        (part.startsWith("_") && part.endsWith("_")))
      return <em key={key}>{part.slice(1, -1)}</em>;
    const link = part.match(/^\[([^\]]+)\]\(([^\s)]+)\)$/);
    if (link && /^https?:\/\//i.test(link[2]))
      return (
        <a key={key} href={link[2]} target="_blank" rel="noreferrer">
          {link[1]}
        </a>
      );
    return part;
  });
}

function tableCells(line) {
  // Keep escaped pipes inside their cell, including on older mobile Safari.
  const cells = [""];
  for (const char of line.trim()) {
    const last = cells.length - 1;
    if (char !== "|") cells[last] += char;
    else if (cells[last].endsWith("\\")) cells[last] = cells[last].slice(0, -1) + "|";
    else cells.push("");
  }
  if (cells[0] === "") cells.shift();
  if (cells.at(-1) === "") cells.pop();
  return cells.map((cell) => cell.trim());
}

function MarkdownTable({ headings, rows }) {
  return (
    <div className="table-scroll" role="region" aria-label="Scrollable table" tabIndex={0}>
      <table>
        <thead><tr>{headings.map((cell, i) => (
          <th key={i} scope="col">{renderInlineMarkdown(cell, 'head-' + i)}</th>
        ))}</tr></thead>
        <tbody>{rows.map((row, i) => (
          <tr key={i}>{headings.map((_, j) => (
            <td key={j}>{renderInlineMarkdown(row[j] || "", i + "-" + j)}</td>
          ))}</tr>
        ))}</tbody>
      </table>
    </div>
  );
}

function MarkdownContent({ content }) {
  const lines = content.replace(/\r/g, "").split("\n");
  const blocks = [];
  let paragraph = [];
  let list = null;
  let code = null;
  let tableEnd = -1;

  const flushParagraph = () => {
    if (paragraph.length) {
      blocks.push(
        <p key={`paragraph-${blocks.length}`}>
          {paragraph.map((line, index) => (
            <span key={index}>
              {index > 0 && <br />}
              {renderInlineMarkdown(line, `inline-${blocks.length}-${index}`)}
            </span>
          ))}
        </p>,
      );
      paragraph = [];
    }
  };
  const flushList = () => {
    if (!list) return;
    const Tag = list.ordered ? "ol" : "ul";
    blocks.push(
      <Tag key={`list-${blocks.length}`}>
        {list.items.map((item, index) => (
          <li key={index}>{renderInlineMarkdown(item, `list-${blocks.length}-${index}`)}</li>
        ))}
      </Tag>,
    );
    list = null;
  };

  lines.forEach((line, index) => {
    if (index < tableEnd) return;
    const fence = line.match(/^\s*```(.*)$/);
    if (fence) {
      if (code) {
        blocks.push(<pre tabIndex={0} key={`code-${blocks.length}`}><code>{code.lines.join("\n")}</code></pre>);
        code = null;
      } else {
        flushParagraph();
        flushList();
        code = { language: fence[1].trim(), lines: [] };
      }
      return;
    }
    if (code) {
      code.lines.push(line);
      return;
    }
    if (!line.trim()) {
      flushParagraph();
      flushList();
      return;
    }
    if (line.includes("|") && lines[index + 1]?.includes("-")) {
      const headings = tableCells(line);
      const separators = tableCells(lines[index + 1]);
      if (headings.length && headings.length === separators.length &&
          separators.every((cell) => /^:?-{3,}:?$/.test(cell))) {
        flushParagraph();
        flushList();
        tableEnd = index + 2;
        const rows = [];
        while (lines[tableEnd]?.includes("|")) rows.push(tableCells(lines[tableEnd++]));
        blocks.push(<MarkdownTable key={'table-' + index} headings={headings} rows={rows} />);
        return;
      }
    }
    const heading = line.match(/^\s*(#{1,6})\s+(.+?)\s*#*$/);
    if (heading) {
      flushParagraph();
      flushList();
      const Tag = `h${heading[1].length}`;
      blocks.push(<Tag key={`heading-${index}`}>{renderInlineMarkdown(heading[2], `heading-${index}`)}</Tag>);
      return;
    }
    const quote = line.match(/^\s*>\s?(.*)$/);
    if (quote) {
      flushParagraph();
      flushList();
      blocks.push(<blockquote key={`quote-${index}`}>{renderInlineMarkdown(quote[1], `quote-${index}`)}</blockquote>);
      return;
    }
    if (/^\s*([-*_])(?:\s*\1){2,}\s*$/.test(line)) {
      flushParagraph();
      flushList();
      blocks.push(<hr key={`rule-${index}`} />);
      return;
    }
    const listItem = line.match(/^\s*(?:([-+*])|(\d+\.))\s+(.+)$/);
    if (listItem) {
      flushParagraph();
      const ordered = Boolean(listItem[2]);
      if (!list || list.ordered !== ordered) {
        flushList();
        list = { ordered, items: [] };
      }
      list.items.push(listItem[3]);
      return;
    }
    flushList();
    paragraph.push(line);
  });
  if (code) blocks.push(<pre tabIndex={0} key={`code-${blocks.length}`}><code>{code.lines.join("\n")}</code></pre>);
  flushParagraph();
  flushList();
  return <div className="markdown-content">{blocks}</div>;
}

// A native modal keeps focus inside the topmost layer and restores it on close.
function Modal({ children, onClose, className = "", ...props }) {
  const ref = useRef(null);
  useLayoutEffect(() => {
    const dialog = ref.current;
    dialog.showModal();
    return () => dialog.close();
  }, []);

  return (
    <dialog
      {...props}
      ref={ref}
      className={`modal-backdrop ${className}`}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      {children}
    </dialog>
  );
}

function CorpusModal({ onClose }) {
  const [query, setQuery] = useState("");
  const normalizedQuery = query.trim().toLowerCase();
  const visibleCategories = ACT_CATEGORIES.map((category) => ({
    ...category,
    acts: category.acts.filter((act) => act.toLowerCase().includes(normalizedQuery)),
  })).filter((category) => category.acts.length);
  const visibleActCount = visibleCategories.reduce((count, category) => count + category.acts.length, 0);

  return (
    <Modal onClose={onClose} aria-labelledby="corpus-title">
      <section className="corpus-modal">
        <div className="corpus-modal-header">
          <div>
            <p className="eyebrow">LEXRAG CORPUS</p>
            <h2 id="corpus-title">Acts in the library</h2>
            <p className="corpus-summary">Browse the statutes currently available for legal research.</p>
          </div>
          <button className="modal-close" onClick={onClose} aria-label="Close corpus library">×</button>
        </div>
        <div className="corpus-toolbar">
          <label className="corpus-search"><span aria-hidden="true">⌕</span><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search acts…" aria-label="Search acts in corpus" autoFocus={!window.matchMedia("(pointer: coarse)").matches} /></label>
          <span className="corpus-count">{normalizedQuery ? `${visibleActCount} matches` : `${ACT_COUNT} acts`}</span>
        </div>
        <div className="corpus-list">
          {visibleCategories.length ? visibleCategories.map((category) => (
            <section className="corpus-category" key={category.name}>
              <div className="category-heading"><h3>{category.name}</h3><span>{category.acts.length}</span></div>
              <div className="act-grid">{category.acts.map((act) => <div className="act-card" key={act}>{act}</div>)}</div>
            </section>
          )) : <div className="corpus-empty">No acts match “{query}”.</div>}
        </div>
      </section>
    </Modal>
  );
}

function DeleteSessionModal({ session, busy, onCancel, onConfirm }) {
  return (
    <Modal
      className="delete-backdrop"
      onClose={() => { if (!busy) onCancel(); }}
      aria-labelledby="delete-session-title"
      aria-describedby="delete-session-description"
    >
      <section className="delete-modal">
        <div className="delete-modal-icon" aria-hidden="true">
          <svg viewBox="0 0 24 24" fill="none">
            <path d="M4.5 7h15M9 7V4.5h6V7m-8.5 0 1 13h9l1-13M10 10.5v6m4-6v6" />
          </svg>
        </div>
        <h2 id="delete-session-title">Delete chat?</h2>
        <p id="delete-session-description">
          Are you sure you want to delete “{session.title}”? This will
          permanently delete this conversation and all its messages. This
          action cannot be undone.
        </p>
        <div className="delete-modal-actions">
          <button
            type="button"
            className="delete-cancel"
            disabled={busy}
            onClick={onCancel}
          >
            Cancel
          </button>
          <button
            type="button"
            className="delete-confirm"
            disabled={busy}
            onClick={onConfirm}
          >
            {busy && <span className="delete-spinner" aria-hidden="true" />}
            {busy ? "Deleting…" : "Delete"}
          </button>
        </div>
      </section>
    </Modal>
  );
}

function App() {
  useVisualViewport();
  const auth = useAuth();
  if (!supabase)
    return (
      <div className="config-error">
        Set VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY to start LexRAG.
      </div>
    );
  if (!auth.ready || auth.screen === "checking")
    return <div className="loading-screen" role="status">Loading LexRAG…</div>;
  if (auth.screen)
    return <RecoveryScreen key={`${auth.screen}:${auth.user?.id}`} {...auth} />;
  if (!auth.user) return <AuthScreen success={auth.notice} />;
  return <Chat key={auth.user.id} user={auth.user} />;
}

function SidebarButton({ open, expanded = open, compact, onClick, buttonRef }) {
  const label = compact
    ? (open ? "Close navigation" : "Open navigation")
    : (open ? "Collapse sidebar" : "Expand sidebar");
  return (
    <button
      ref={buttonRef}
      className="sidebar-toggle"
      type="button"
      aria-label={label}
      title={label}
      aria-controls={expanded ? "chat-sidebar" : undefined}
      aria-expanded={expanded}
      onClick={onClick}
    >
      <svg viewBox="0 0 24 24" aria-hidden="true">
        {compact && open ? <path d="m6 6 12 12M18 6 6 18" /> :
          compact ? <path d="M3 5.5h18M3 12h18M3 18.5h18" /> :
          <>
            <rect x="3" y="4" width="18" height="16" rx="3" />
            <path d="M9 4v16" />
            <path d={open ? "m16.5 9-3 3 3 3" : "m13.5 9 3 3-3 3"} />
          </>}
      </svg>
    </button>
  );
}

function Chat({ user }) {
  const compact = useCompactLayout();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const openButtonRef = useRef(null);
  const collapseButtonRef = useRef(null);
  const [changingPassword, setChangingPassword] = useState(false);
  const [restoringSession, setRestoringSession] = useState(true);
  const [sessions, setSessions] = useState([]);
  const [activeId, setActiveId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [prompt, setPrompt] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [error, setError] = useState("");
  const [corpusOpen, setCorpusOpen] = useState(false);
  const [openMenuId, setOpenMenuId] = useState(null);
  const [menuPosition, setMenuPosition] = useState({ top: 0, left: 0 });
  const [editingSessionId, setEditingSessionId] = useState(null);
  const [editedTitle, setEditedTitle] = useState("");
  const [renameBusyId, setRenameBusyId] = useState(null);
  const [deleteSession, setDeleteSession] = useState(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const scrollRef = useRef(null);
  const followRef = useRef(true);
  const [showJump, setShowJump] = useState(false);
  const textareaRef = useRef(null);
  const renameInputRef = useRef(null);
  const renameSaveInFlightRef = useRef(new Set());
  const menuTriggerRefs = useRef(new Map());
  const activeIdRef = useRef(null);
  const listVersion = useRef(0);
  const historyVersion = useRef(0);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const streamControllerRef = useRef(null);
  const removedSessionIdsRef = useRef(new Set());
  const pendingDeleteIdsRef = useRef(new Set());
  const noticeTimerRef = useRef(null);
  const activeSessionStorageKey = `lexrag-active-session:${user.id}`;

  // Desktop collapse is independent of the temporary phone drawer.
  const [previousCompact, setPreviousCompact] = useState(compact);
  if (previousCompact !== compact) {
    setPreviousCompact(compact);
    setDrawerOpen(false);
    setOpenMenuId(null);
  }

  function toggleSidebar() {
    setOpenMenuId(null);
    if (compact) {
      // WebKit doesn't focus a tapped button. Give the dialog a return target.
      if (!drawerOpen) openButtonRef.current?.focus({ preventScroll: true });
      setDrawerOpen(!drawerOpen);
    } else {
      setCollapsed(!collapsed);
      const focusTarget = collapsed ? collapseButtonRef : openButtonRef;
      requestAnimationFrame(() => focusTarget.current?.focus());
    }
  }

  function closeDrawer() {
    setOpenMenuId(null);
    setDrawerOpen(false);
  }

  useEffect(() => {
    if (!openMenuId) return undefined;
    document.querySelector(".session-menu-popover button")?.focus();
    const handlePointerDown = (event) => {
      if (event.target.closest?.(".session-menu-popover")) return;
      const trigger = event.target.closest?.(".session-menu-trigger");
      if (trigger?.dataset.sessionMenuTrigger === openMenuId) return;
      setOpenMenuId(null);
    };
    const handleKeyDown = (event) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      setOpenMenuId(null);
      menuTriggerRefs.current.get(openMenuId)?.focus();
    };
    document.addEventListener("pointerdown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("pointerdown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [openMenuId]);

  useEffect(() => {
    if (!editingSessionId) return;
    renameInputRef.current?.focus();
    renameInputRef.current?.select();
  }, [editingSessionId]);

  useEffect(() => () => {
    window.clearTimeout(noticeTimerRef.current);
    streamControllerRef.current?.controller.abort();
  }, []);
  const loadSessions = useCallback(async () => {
    const version = ++listVersion.current;
    try {
      const loadedSessions = (await (await apiFetch("/sessions")).json()).filter(
        (session) =>
          !removedSessionIdsRef.current.has(session.session_id) &&
          !pendingDeleteIdsRef.current.has(session.session_id),
      );
      if (version !== listVersion.current) return null;
      setSessions((current) => loadedSessions.map((item) =>
        renameSaveInFlightRef.current.has(item.session_id)
          ? current.find((old) => old.session_id === item.session_id) ?? item
          : item,
      ));
      return loadedSessions;
    } catch (e) {
      if (version === listVersion.current) setError(e.message);
      return null;
    }
  }, []);
  const selectSession = useCallback(async (id) => {
    const activeStream = streamControllerRef.current;
    if (activeIdRef.current === id && activeStream?.sessionId === id) return;
    if (activeStream && activeStream.sessionId !== id) {
      activeStream.controller.abort();
      streamControllerRef.current = null;
      setStreaming(false);
    }
    const version = ++historyVersion.current;
    setLoadingHistory(true);
    setMessages([]);
    setPrompt("");
    activeIdRef.current = id;
    setActiveId(id);
    if (activeSessionStorageKey) {
      window.localStorage.setItem(activeSessionStorageKey, id);
    }
    setError("");
    try {
      const loadedMessages = (
        await (await apiFetch(`/sessions/${id}/messages`)).json()
      ).map(
          (message) => ({ ...message, thinking: [] }),
        );
      if (version === historyVersion.current && activeIdRef.current === id && !removedSessionIdsRef.current.has(id)) {
        followRef.current = true;
        setShowJump(false);
        setMessages(loadedMessages);
      }
    } catch (e) {
      if (version === historyVersion.current) setError(e.message);
    } finally {
      if (version === historyVersion.current) setLoadingHistory(false);
    }
  }, [activeSessionStorageKey]);
  useEffect(() => {
    let cancelled = false;

    async function restoreSession() {
      await Promise.resolve();
      if (cancelled) return;

      setRestoringSession(true);
      const savedSessionId = window.localStorage.getItem(activeSessionStorageKey);
      const loadedSessions = await loadSessions();
      if (cancelled) return;

      if (
        savedSessionId &&
        loadedSessions?.some((session) => session.session_id === savedSessionId)
      ) {
        await selectSession(savedSessionId);
        if (!cancelled) setRestoringSession(false);
      } else if (savedSessionId && loadedSessions) {
        // The conversation may have been deleted on another device.
        window.localStorage.removeItem(activeSessionStorageKey);
        setRestoringSession(false);
      } else {
        setRestoringSession(false);
      }

      apiFetch("/users/sync", {
        method: "POST",
        body: JSON.stringify({ username: user.email || user.id }),
      }).catch(() => {});
    }

    void restoreSession();
    return () => {
      cancelled = true;
    };
  }, [user.id, user.email, activeSessionStorageKey, loadSessions, selectSession]);
  const jumpToBottom = useCallback(() => {
    const scroll = scrollRef.current;
    if (!scroll) return;
    followRef.current = true;
    scroll.scrollTop = scroll.scrollHeight;
    setShowJump(false);
  }, []);

  function trackScroll(event) {
    const scroll = event.currentTarget;
    const gap = scroll.scrollHeight - scroll.clientHeight - scroll.scrollTop;
    followRef.current = gap < 48;
    setShowJump(!followRef.current);
  }

  // Follow streamed text and composer/keyboard resizes only while pinned.
  useLayoutEffect(() => {
    const scroll = scrollRef.current;
    if (!scroll) return;
    const observer = new ResizeObserver(() => {
      if (!messages.length) scroll.scrollTop = 0;
      else if (followRef.current) scroll.scrollTop = scroll.scrollHeight;
      else if (scroll.scrollHeight <= scroll.scrollTop + scroll.clientHeight + 1) jumpToBottom();
    });
    observer.observe(scroll);
    observer.observe(scroll.firstElementChild);
    return () => observer.disconnect();
  }, [restoringSession, messages.length, jumpToBottom]);

  useLayoutEffect(() => {
    const scroll = scrollRef.current;
    if (scroll && followRef.current) scroll.scrollTop = messages.length ? scroll.scrollHeight : 0;
  }, [messages, restoringSession]);

  useLayoutEffect(() => {
    const textarea = textareaRef.current;
    if (!textarea) return;
    function resize() {
      textarea.style.height = "auto";
      textarea.style.height = textarea.scrollHeight + "px";
    }
    resize();
    let width = textarea.clientWidth;
    let frame;
    const observer = new ResizeObserver(() => {
      if (textarea.clientWidth === width) return;
      width = textarea.clientWidth;
      // Reflow wrapped lines after the observer finishes delivering sizes.
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(resize);
    });
    observer.observe(textarea);
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
    };
  }, [prompt, restoringSession]);

  function showNotice(message) {
    window.clearTimeout(noticeTimerRef.current);
    setNotice(message);
    noticeTimerRef.current = window.setTimeout(() => setNotice(""), 3200);
  }

  function openSessionMenu(event, sessionId) {
    event.preventDefault();
    event.stopPropagation();
    if (openMenuId === sessionId) {
      setOpenMenuId(null);
      return;
    }
    const rect = event.currentTarget.getBoundingClientRect();
    const view = window.visualViewport;
    const minY = (view?.offsetTop || 0) + 8;
    const maxY = minY + (view?.height || window.innerHeight) - 16;
    const menuHeight = 100;
    const left = Math.max(8, Math.min(rect.right - 184, window.innerWidth - 192));
    const below = rect.bottom + 6;
    const top = below + menuHeight <= maxY ? below : Math.max(minY, rect.top - menuHeight - 6);
    setMenuPosition({ top, left });
    setOpenMenuId(sessionId);
  }

  function beginRename(session) {
    setOpenMenuId(null);
    setEditingSessionId(session.session_id);
    setEditedTitle(session.title);
  }

  function cancelRename() {
    setEditingSessionId(null);
    setEditedTitle("");
  }

  async function saveRename(sessionId, submittedTitle = editedTitle) {
    if (renameBusyId === sessionId || renameSaveInFlightRef.current.has(sessionId)) return;
    const title = submittedTitle.trim();
    const session = sessions.find((item) => item.session_id === sessionId);
    if (!session) {
      cancelRename();
      return;
    }
    if (!title) {
      setError("Conversation title cannot be empty.");
      showNotice("Enter a title before saving.");
      setEditedTitle(session.title);
      cancelRename();
      return;
    }
    if (title.length > 100) {
      setError("Conversation titles can be up to 100 characters.");
      showNotice("Title is too long.");
      return;
    }
    const oldTitle = session.title;
    if (title === oldTitle) {
      cancelRename();
      return;
    }

    setError("");
    ++listVersion.current;
    renameSaveInFlightRef.current.add(sessionId);
    setSessions((current) => current.map((item) =>
      item.session_id === sessionId ? { ...item, title } : item,
    ));
    cancelRename();
    setRenameBusyId(sessionId);
    try {
      const updated = await (
        await apiFetch(`/sessions/${sessionId}`, {
          method: "PATCH",
          body: JSON.stringify({ title }),
        })
      ).json();
      setSessions((current) => current.map((item) =>
        item.session_id === sessionId ? { ...item, ...updated } : item,
      ));
      showNotice("Conversation renamed.");
    } catch (e) {
      setSessions((current) => current.map((item) =>
        item.session_id === sessionId && item.title === title
          ? { ...item, title: oldTitle }
          : item,
      ));
      setError(e.message);
      showNotice("Could not rename conversation.");
    } finally {
      ++listVersion.current;
      renameSaveInFlightRef.current.delete(sessionId);
      setRenameBusyId(null);
    }
  }

  async function deleteConversation() {
    if (!deleteSession || deleteBusy) return;
    const session = deleteSession;
    const sessionId = session.session_id;
    setDeleteBusy(true);
    setError("");
    pendingDeleteIdsRef.current.add(sessionId);
    if (activeIdRef.current === sessionId) {
      const activeStream = streamControllerRef.current;
      if (activeStream?.sessionId === sessionId) activeStream.controller.abort();
    }

    try {
      await apiFetch(`/sessions/${sessionId}`, { method: "DELETE" });
      removedSessionIdsRef.current.add(sessionId);
      pendingDeleteIdsRef.current.delete(sessionId);
      setSessions((current) => current.filter((item) => item.session_id !== sessionId));
      setDeleteSession(null);
      showNotice("Conversation deleted.");
      if (activeIdRef.current === sessionId) newChat();
    } catch (e) {
      pendingDeleteIdsRef.current.delete(sessionId);
      setDeleteSession(null);
      setError(e.message);
      showNotice("Could not delete conversation.");
      await loadSessions();
      if (activeIdRef.current === sessionId) {
        try {
          const restored = await (await apiFetch(`/sessions/${sessionId}/messages`)).json();
          if (activeIdRef.current === sessionId) {
            setMessages(restored.map((message) => ({ ...message, thinking: [] })));
          }
        } catch {
          /* Keep the visible conversation and report the delete failure above. */
        }
      }
    } finally {
      setDeleteBusy(false);
    }
  }

  function newChat() {
    ++historyVersion.current;
    setLoadingHistory(false);
    streamControllerRef.current?.controller.abort();
    streamControllerRef.current = null;
    setStreaming(false);
    activeIdRef.current = null;
    setActiveId(null);
    if (activeSessionStorageKey) {
      window.localStorage.removeItem(activeSessionStorageKey);
    }
    jumpToBottom();
    setMessages([]);
    setPrompt("");
    setError("");
  }
  async function sendPrompt(event) {
    event?.preventDefault();
    const query = prompt.trim();
    if (!query || streaming || loadingHistory || streamControllerRef.current) return;
    jumpToBottom();
    setPrompt("");
    setError("");
    setStreaming(true);
    let threadId = activeId;
    const replyId = Symbol("reply");
    const stream = { sessionId: threadId, controller: new AbortController() };
    streamControllerRef.current = stream;
    const isCurrentStream = () =>
      streamControllerRef.current === stream &&
      activeIdRef.current === threadId &&
      !removedSessionIdsRef.current.has(threadId);
    setMessages((current) => [
      ...current,
      { role: "user", content: query, thinking: [] },
      {
        role: "agent",
        replyId,
        content: "",
        thinking: initialSteps(),
      },
    ]);
    try {
      if (!threadId) {
        const created = await (
          await apiFetch("/sessions", {
            method: "POST",
            body: JSON.stringify({ query }),
            signal: stream.controller.signal,
          })
        ).json();
        if (!isCurrentStream()) return;
        ++listVersion.current;
        threadId = created.session_id;
        stream.sessionId = threadId;
        activeIdRef.current = threadId;
        setActiveId(threadId);
        if (activeSessionStorageKey) {
          window.localStorage.setItem(activeSessionStorageKey, threadId);
        }
        setSessions((current) => [
          { ...created, updated_at: new Date().toISOString() },
          ...current.filter((item) => item.session_id !== threadId),
        ]);
      }
      const response = await apiFetch("/agent/chat", {
        method: "POST",
        body: JSON.stringify({ query, thread_id: threadId }),
        signal: stream.controller.signal,
      });
      if (!response.body)
        throw new Error("The server did not return a stream.");
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let receivedText = false;
      let buffer = "";
      const handle = (eventText) => {
        const lines = eventText.split("\n");
        const type = lines
          .find((line) => line.startsWith("event:"))
          ?.slice(6)
          .trim();
        const dataLine = lines.find((line) => line.startsWith("data:"));
        // A short stream can finish before React applies its last update.
        // Check ownership now and match the reply in the queued state update.
        if (!type || !dataLine || !isCurrentStream()) return;
        const data = JSON.parse(dataLine.slice(5).trim());
        if (type === "message" && data.text?.trim()) receivedText = true;
        if (type === "error") throw new Error(data.error);
        if (!["message", "phase", "thinking_start", "thinking_end"].includes(type)) return;
        setMessages((current) => current.map((message) => {
          if (message.replyId !== replyId) return message;
          return type === "message"
            ? { ...message, content: message.content + data.text }
            : { ...message, thinking: updateSteps(message.thinking, type, data) };
        }));
      };
      while (true) {
        const { value, done } = await reader.read();
        buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
        const parts = buffer.split(/\r?\n\r?\n/);
        buffer = parts.pop() || "";
        parts.forEach(handle);
        if (done) break;
      }
      if (buffer.trim()) handle(buffer);
      if (!receivedText) throw new Error("The response was empty. Please retry.");
      if (isCurrentStream()) await loadSessions();
    } catch (e) {
      if (!stream.controller.signal.aborted && isCurrentStream()) {
        setError(e.message);
        setMessages((current) =>
          current.map((message) =>
            message.replyId === replyId && !message.content
              ? { ...message, content: "I couldn’t complete that request." }
              : message,
          ),
        );
      }
    } finally {
      if (streamControllerRef.current === stream) {
        streamControllerRef.current = null;
        setStreaming(false);
      }
    }
  }
  if (restoringSession)
    return <div className="loading-screen">Loading conversation…</div>;
  const sidebar = (
    <aside id="chat-sidebar" className="sidebar" aria-label="Chat navigation">
        <div className="sidebar-top">
          <div className="brand-lockup">
            <div className="brand-mark small">
              L<span>×</span>
            </div>
            <span>LexRAG</span>
            <SidebarButton open compact={compact} buttonRef={collapseButtonRef} onClick={toggleSidebar} />
          </div>
          <button className="new-chat" onClick={() => { closeDrawer(); newChat(); }}>
            <span>＋</span> New chat
          </button>
          <button className="corpus-button" aria-haspopup="dialog" onClick={(event) => {
            event.currentTarget.focus({ preventScroll: true });
            setCorpusOpen(true);
          }}>
            <span className="corpus-button-icon" aria-hidden="true">▦</span>
            <span>Acts in corpus</span>
            <span className="corpus-button-count">{ACT_COUNT}</span>
          </button>
        </div>
        <div className="session-heading">Your conversations</div>
        <nav className="sessions" aria-label="Conversations" onScroll={() => setOpenMenuId(null)}>
          {sessions.map((session) => {
            const editing = editingSessionId === session.session_id;
            return (
              <div className="session-row" key={session.session_id}>
                {editing ? (
                  <>
                    <span className="session-icon" aria-hidden="true">◌</span>
                    <input
                      ref={renameInputRef}
                      className="session-title-input"
                      value={editedTitle}
                      maxLength={100}
                      enterKeyHint="done"
                      aria-label={`Rename ${session.title}`}
                      onChange={(event) => setEditedTitle(event.target.value)}
                      onBlur={() => saveRename(session.session_id)}
                      onKeyDown={(event) => {
                        if (event.nativeEvent.isComposing) return;
                        if (event.key === "Enter") {
                          event.preventDefault();
                          void saveRename(session.session_id);
                        }
                        if (event.key === "Escape") {
                          event.preventDefault();
                          event.stopPropagation();
                          cancelRename();
                        }
                      }}
                    />
                  </>
                ) : (
                  <button
                    type="button"
                    className={
                      activeId === session.session_id
                        ? "session active"
                        : "session"
                    }
                    aria-current={activeId === session.session_id ? "page" : undefined}
                    onClick={() => {
                      closeDrawer();
                      selectSession(session.session_id);
                    }}
                    title={cleanMarkdown(session.title)}
                  >
                    <span className="session-icon" aria-hidden="true">◌</span>
                    <span className="session-title">{cleanMarkdown(session.title)}</span>
                  </button>
                )}
                <button
                  ref={(element) => {
                    if (element) menuTriggerRefs.current.set(session.session_id, element);
                    else menuTriggerRefs.current.delete(session.session_id);
                  }}
                  type="button"
                  className="session-menu-trigger"
                  data-session-menu-trigger={session.session_id}
                  aria-label={`Conversation options for ${session.title}`}
                  aria-haspopup="menu"
                  aria-expanded={openMenuId === session.session_id}
                  disabled={editing || renameBusyId === session.session_id}
                  onClick={(event) => openSessionMenu(event, session.session_id)}
                >
                  <svg viewBox="0 0 24 24" aria-hidden="true">
                    <circle cx="5" cy="12" r="1.5" />
                    <circle cx="12" cy="12" r="1.5" />
                    <circle cx="19" cy="12" r="1.5" />
                  </svg>
                </button>
              </div>
            );
          })}
        </nav>
        <div className="sidebar-bottom">
          <div className="user-chip">
            <div className="avatar">{(user.email || "U")[0].toUpperCase()}</div>
            <span title={user.email}>{user.email}</span>
          </div>
          <button
            className="logout change-password"
            title="Change Password"
            aria-haspopup="dialog"
            onClick={(event) => {
              event.currentTarget.focus({ preventScroll: true });
              setChangingPassword(true);
            }}
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <rect x="4" y="10" width="16" height="11" rx="3" />
              <path d="M7 10V7a5 5 0 0 1 10 0v3M12 14v3" />
            </svg>
            Change Password
          </button>
          <button className="logout" title="Log out" onClick={() => supabase.auth.signOut()}>
            <span aria-hidden="true">↪</span> Log out
          </button>
        </div>
      {openMenuId && sessions.some((session) => session.session_id === openMenuId) &&
          <div
            className="session-menu-popover"
            role="menu"
            aria-label="Conversation options"
            style={{ top: menuPosition.top, left: menuPosition.left }}
            onKeyDown={(event) => {
              if (event.key === "Tab") {
                setOpenMenuId(null);
                menuTriggerRefs.current.get(openMenuId)?.focus();
                return;
              }
              if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
              const items = Array.from(
                event.currentTarget.querySelectorAll("button[role='menuitem']"),
              );
              if (!items.length) return;
              event.preventDefault();
              const currentIndex = items.indexOf(document.activeElement);
              const nextIndex = event.key === "Home"
                ? 0
                : event.key === "End"
                  ? items.length - 1
                  : (currentIndex + (event.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
              items[nextIndex]?.focus();
            }}
          >
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                const session = sessions.find((item) => item.session_id === openMenuId);
                if (session) beginRename(session);
              }}
            >
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="m4 16.5-.8 4.3 4.3-.8L19.8 7.7a2.1 2.1 0 0 0-3-3L4 16.5Z" />
                <path d="m14.8 6.7 3 3" />
              </svg>
              Rename
            </button>
            <button
              type="button"
              role="menuitem"
              className="session-menu-delete"
              onClick={() => {
                const session = sessions.find((item) => item.session_id === openMenuId);
                setOpenMenuId(null);
                menuTriggerRefs.current.get(openMenuId)?.focus();
                if (session) setDeleteSession(session);
              }}
            >
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M4.5 7h15M9 7V4.5h6V7m-8.5 0 1 13h9l1-13M10 10.5v6m4-6v6" />
              </svg>
              Delete
            </button>
          </div>}
    </aside>
  );
  const notification = notice && (
    <div className="history-toast" role="status" aria-live="polite">{notice}</div>
  );
  return (
    <main className="app-shell">
      {compact ? drawerOpen && (
        <Modal className="drawer" aria-label="Navigation" onClose={closeDrawer}>
          {sidebar}
          {notification}
        </Modal>
      ) : !collapsed && sidebar}
      <section className="chat-panel">
        <header className="topbar">
          {(compact || collapsed) && (
            <SidebarButton open={false} expanded={drawerOpen} compact={compact}
              buttonRef={openButtonRef} onClick={toggleSidebar} />
          )}
          <span className="mobile-brand">LexRAG</span>
          <span className="status-pill">
            <span /> Legal research assistant
          </span>
        </header>
        <div className="message-scroll" ref={scrollRef} onScroll={trackScroll}>
          <div className={messages.length ? "conversation" : "empty-state"}>
            {!messages.length && (
              <>
                <div className="welcome-mark">
                  L<span>×</span>
                </div>
                <h1>What can I help you research?</h1>
                <p>Ask about Indian law, statutes, and legal concepts.</p>
                <div className="suggestions">
                  <button
                    onClick={() =>
                      setPrompt(examples[0])
                    }
                  >
                    Essentials of a valid contract
                  </button>
                  <button
                    onClick={() =>
                      setPrompt(examples[1])
                    }
                  >
                    Remedies for breach of contract
                  </button>
                </div>
              </>
            )}
            {messages.map((message, index) => (
              <article
                className={`message ${message.role}`}
                key={`${message.created_at || "live"}-${index}`}
              >
                <div className="message-label">
                  {message.role === "user" ? "You" : "LexRAG"}
                </div>
                {message.role === "agent" && (
                  <Thinking
                    items={message.thinking}
                    streaming={streaming && index === messages.length - 1}
                  />
                )}
                <div className="message-content">
                  {message.content ? <MarkdownContent content={message.content} /> :
                    (streaming && index === messages.length - 1 ? (
                      <span className="typing">
                        <i />
                        <i />
                        <i />
                      </span>
                    ) : (
                      ""
                    ))}
                </div>
              </article>
            ))}
          </div>
        </div>
        {!drawerOpen && notification}
        <form className="composer-wrap" onSubmit={sendPrompt}>
          {loadingHistory && <div role="status">Loading conversation…</div>}
          {error && <div className="error-toast" role="status">{error}</div>}
          {showJump && messages.length > 0 && (
            <button className="jump-bottom" type="button" onClick={jumpToBottom}
              aria-label="Scroll to bottom" title="Scroll to bottom">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v16m-7-7 7 7 7-7" /></svg>
            </button>
          )}
          <div className="composer">
            {demo ? (
              <select className="demo-question" aria-label="Choose an example question"
                value={prompt} onChange={(event) => setPrompt(event.target.value)}>
                <option value="">Choose an example question…</option>
                {examples.map((question) => <option key={question}>{question}</option>)}
              </select>
            ) : <textarea
              ref={textareaRef}
              value={prompt}
              onChange={(event) => setPrompt(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing &&
                    !window.matchMedia("(pointer: coarse)").matches) {
                  event.preventDefault();
                  sendPrompt(event);
                }
              }}
              placeholder="Ask a legal question…"
              rows="1"
              aria-label="Ask a legal question"
            />}
            <button
              className="send-button"
              onMouseDown={(event) => event.preventDefault()}
              type="submit"
              disabled={!prompt.trim() || streaming || loadingHistory}
              aria-label="Send prompt"
            >
              {streaming ? <span className="stop-square" /> : "↑"}
            </button>
          </div>
          <p className="composer-note">
            {release
              ? "Gemini processes saved chat context. Keep questions and titles free of personal or confidential details. Verify legal sources."
              : "LexRAG can make mistakes. Verify important legal information."}
          </p>
        </form>
      </section>
      {corpusOpen && <CorpusModal onClose={() => setCorpusOpen(false)} />}
      {changingPassword && (
        <ChangePassword
          user={user}
          onClose={() => setChangingPassword(false)}
          onSaved={() => {
            setChangingPassword(false);
            showNotice("Password updated successfully.");
          }}
        />
      )}
      {deleteSession && (
        <DeleteSessionModal
          session={deleteSession}
          busy={deleteBusy}
          onCancel={() => {
            if (!deleteBusy) setDeleteSession(null);
          }}
          onConfirm={deleteConversation}
        />
      )}
    </main>
  );
}

export default App;
