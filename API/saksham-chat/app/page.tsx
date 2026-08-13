"use client";

import { useState, useRef, useEffect, useCallback } from "react";
import { v4 as uuidv4 } from "uuid";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

const GATEWAY = process.env.NEXT_PUBLIC_GATEWAY_URL ?? "http://localhost:8000";
const STORAGE_KEY = "saksham_workspace_v1";

/* ────────────────────────────────────────────────────────────
   Types
──────────────────────────────────────────────────────────── */

type Check = { grounded: boolean; unsupported: string[]; score: number };

type Message = {
  id: string;
  role: "user" | "assistant";
  content: string;
  attachedFiles?: string[];
  sources?: string[];
  grounded?: boolean;
  check?: Check;
  language?: string;
  loading?: boolean;
  error?: boolean;
  feedback?: "up" | "down" | null;
  question?: string; // the user question this answer responds to (for retry)
};

type Chat = {
  id: string;
  title: string;
  projectId: string | null;
  messages: Message[];
  createdAt: number;
};

type Project = {
  id: string;
  name: string;
  createdAt: number;
};

type Workspace = {
  projects: Project[];
  chats: Chat[];
  activeChatId: string | null;
  theme: "light" | "dark";
};

const EMPTY_WS: Workspace = { projects: [], chats: [], activeChatId: null, theme: "light" };

function loadWorkspace(): Workspace {
  if (typeof window === "undefined") return EMPTY_WS;
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) return { ...EMPTY_WS, ...JSON.parse(raw) };
  } catch { /* corrupt state */ }
  return EMPTY_WS;
}

/* ────────────────────────────────────────────────────────────
   Icons (inline SVG, no dependency)
──────────────────────────────────────────────────────────── */

const Icon = {
  Plus: () => <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round"><path d="M12 5v14M5 12h14"/></svg>,
  Chat: () => <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>,
  Folder: () => <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>,
  Trash: () => <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2m3 0v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/></svg>,
  Menu: () => <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><path d="M3 12h18M3 6h18M3 18h18"/></svg>,
  Sun: () => <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4M2 12h2m16 0h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>,
  Moon: () => <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M21 12.8A9 9 0 1 1 11.2 3 7 7 0 0 0 21 12.8z"/></svg>,
  Shield: ({ color }: { color?: string }) => <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke={color || "currentColor"} strokeWidth="2.2"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>,
  Check: () => <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3.5"><polyline points="20 6 9 17 4 12"/></svg>,
  Copy: () => <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>,
  Retry: () => <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><path d="M1 4v6h6M23 20v-6h-6"/><path d="M20.5 9A9 9 0 0 0 5.6 5.6L1 10m22 4-4.6 4.4A9 9 0 0 1 3.5 15"/></svg>,
  ThumbUp: ({ filled }: { filled?: boolean }) => <svg width="12" height="12" viewBox="0 0 24 24" fill={filled ? "currentColor" : "none"} stroke="currentColor" strokeWidth="2" strokeLinejoin="round"><path d="M7 10v12M15 5.9 14 10h5.8a2 2 0 0 1 1.9 2.6l-2.3 7a2 2 0 0 1-1.9 1.4H7V10l4-8a2.4 2.4 0 0 1 4 1.9z"/></svg>,
  ThumbDown: ({ filled }: { filled?: boolean }) => <svg width="12" height="12" viewBox="0 0 24 24" fill={filled ? "currentColor" : "none"} stroke="currentColor" strokeWidth="2" strokeLinejoin="round"><path d="M17 14V2M9 18.1 10 14H4.2a2 2 0 0 1-1.9-2.6l2.3-7A2 2 0 0 1 6.5 3H17v11l-4 8a2.4 2.4 0 0 1-4-1.9z"/></svg>,
  Paperclip: () => <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><path d="m21.4 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l8.57-8.57A4 4 0 1 1 18 8.84l-8.59 8.57a2 2 0 0 1-2.83-2.83l8.49-8.48"/></svg>,
  Mic: () => <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2M12 19v3"/></svg>,
  Send: () => <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"><path d="M12 19V5M5 12l7-7 7 7"/></svg>,
  Stop: () => <svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="6" width="12" height="12" rx="2"/></svg>,
  Chevron: ({ open }: { open?: boolean }) => <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" style={{ transform: open ? "rotate(90deg)" : "none", transition: "transform 0.18s" }}><polyline points="9 18 15 12 9 6"/></svg>,
  Book: () => <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg>,
  File: () => <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>,
};

/* ────────────────────────────────────────────────────────────
   Voice input hook (Web Speech API)
──────────────────────────────────────────────────────────── */

function useVoiceInput(onResult: (text: string) => void) {
  const [listening, setListening] = useState(false);
  const [supported, setSupported] = useState(false);
  const recogRef = useRef<any>(null);

  useEffect(() => {
    const SR = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    if (!SR) return;
    setSupported(true);
    const recog = new SR();
    recog.lang = "en-IN";
    recog.interimResults = false;
    recog.maxAlternatives = 1;
    recog.onresult = (e: any) => {
      const text = e.results[0][0].transcript;
      onResult(text);
      setListening(false);
    };
    recog.onerror = () => setListening(false);
    recog.onend = () => setListening(false);
    recogRef.current = recog;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const toggle = () => {
    if (!recogRef.current) return;
    if (listening) {
      recogRef.current.stop();
      setListening(false);
    } else {
      recogRef.current.start();
      setListening(true);
    }
  };

  return { listening, supported, toggle };
}

/* ────────────────────────────────────────────────────────────
   Small components
──────────────────────────────────────────────────────────── */

function Avatar({ size = 28 }: { size?: number }) {
  return (
    <div style={{
      width: size, height: size, borderRadius: "50%", flexShrink: 0,
      background: "linear-gradient(135deg, #f97316 0%, #ea580c 100%)",
      display: "flex", alignItems: "center", justifyContent: "center",
      fontSize: size * 0.42, fontWeight: 700, color: "#FFFFFF",
    }}>S</div>
  );
}

function Badge({ grounded, score }: { grounded: boolean; score?: number }) {
  const pct = score !== undefined ? Math.round(score * 100) : null;
  const good = grounded;
  return (
    <span style={{
      display: "inline-flex", alignItems: "center", gap: 4,
      fontSize: 11, padding: "3px 9px", borderRadius: 99, fontWeight: 600,
      background: good ? "var(--green-dim)" : "var(--red-dim)",
      color: good ? "var(--green)" : "var(--red)",
      border: `1px solid ${good ? "rgba(22,163,74,0.25)" : "rgba(220,38,38,0.25)"}`,
    }}>
      {good ? <Icon.Check /> : <Icon.Shield />}
      {good ? `Verified${pct !== null ? ` ${pct}%` : ""}` : "Low confidence"}
    </span>
  );
}

function ActionBtn({ onClick, active, title, children }: {
  onClick: () => void; active?: boolean; title: string; children: React.ReactNode;
}) {
  return (
    <button onClick={onClick} title={title} style={{
      display: "inline-flex", alignItems: "center", gap: 5,
      fontSize: 11.5, padding: "5px 9px", borderRadius: 7, fontWeight: 500,
      background: active ? "var(--accent-dim)" : "transparent",
      color: active ? "var(--accent)" : "var(--text-muted)",
      border: `1px solid ${active ? "rgba(249,115,22,0.35)" : "var(--border)"}`,
      transition: "all 0.15s",
    }}>
      {children}
    </button>
  );
}

/* ── DeepSeek-style collapsible verification ── */
function VerificationPanel({ check }: { check: Check }) {
  const [open, setOpen] = useState(false);
  const pct = Math.round((check.score ?? 0) * 100);
  const passed = check.grounded && pct >= 70;
  const realIssues = (check.unsupported || []).filter(u => u !== "JSON parse failed");
  return (
    <div style={{
      marginTop: 12, border: "1px solid var(--border-soft)",
      borderRadius: "var(--radius-sm)", overflow: "hidden", background: "var(--surface-2)",
    }}>
      <button onClick={() => setOpen(o => !o)} style={{
        width: "100%", display: "flex", alignItems: "center", gap: 8,
        padding: "9px 13px", background: "transparent", border: "none",
        color: "var(--text-muted)", fontSize: 12.5, fontWeight: 500, textAlign: "left",
      }}>
        <Icon.Chevron open={open} />
        <Icon.Shield color={passed ? "var(--green)" : "var(--red)"} />
        <span>Grounding verification</span>
        <span style={{
          marginLeft: "auto", fontFamily: "var(--mono)", fontSize: 11.5,
          color: passed ? "var(--green)" : "var(--red)", fontWeight: 700,
        }}>{pct}%</span>
      </button>
      {open && (
        <div style={{
          padding: "10px 13px 12px 31px", borderTop: "1px solid var(--border-soft)",
          fontSize: 12.5, lineHeight: 1.6, display: "flex", flexDirection: "column", gap: 6,
        }}>
          <div style={{ display: "flex", gap: 8, color: "var(--text-muted)" }}>
            <span style={{ minWidth: 88, color: "var(--text-dim)" }}>Judge model</span>
            <span style={{ fontFamily: "var(--mono)", fontSize: 11.5 }}>nemotron-3-super (NVIDIA)</span>
          </div>
          <div style={{ display: "flex", gap: 8, color: "var(--text-muted)" }}>
            <span style={{ minWidth: 88, color: "var(--text-dim)" }}>Method</span>
            <span>Every claim cross-checked against retrieved source chunks</span>
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <span style={{ minWidth: 88, color: "var(--text-dim)" }}>Verdict</span>
            {passed
              ? <span style={{ color: "var(--green)" }}>All claims grounded in retrieved sources.</span>
              : realIssues.length > 0
                ? <span style={{ color: "var(--red)" }}>Unsupported: {realIssues.join("; ")}</span>
                : <span style={{ color: "var(--red)" }}>Below grounding threshold — honest refusal returned.</span>}
          </div>
        </div>
      )}
    </div>
  );
}

function SourcesRow({ sources }: { sources: string[] }) {
  const [open, setOpen] = useState(false);
  if (!sources.length) return null;
  return (
    <div style={{ marginTop: 12 }}>
      <button onClick={() => setOpen(o => !o)} style={{
        display: "inline-flex", alignItems: "center", gap: 6,
        fontSize: 11.5, padding: "4px 10px", borderRadius: 7,
        background: "transparent", color: "var(--text-muted)",
        border: "1px solid var(--border)", fontWeight: 500,
      }}>
        <Icon.Book />
        {sources.length} source{sources.length > 1 ? "s" : ""}
        <Icon.Chevron open={open} />
      </button>
      {open && (
        <div style={{ marginTop: 8, display: "flex", flexDirection: "column", gap: 3 }}>
          {sources.map((s, i) => (
            <div key={i} style={{
              fontSize: 12, color: "var(--text-muted)",
              padding: "5px 0 5px 11px", borderLeft: "2px solid var(--accent)",
              fontFamily: "var(--mono)", lineHeight: 1.5, wordBreak: "break-word",
            }}>{s}</div>
          ))}
        </div>
      )}
    </div>
  );
}

/* ────────────────────────────────────────────────────────────
   Message bubble
──────────────────────────────────────────────────────────── */

function MessageBubble({ msg, expertMode, onRetry, onFeedback }: {
  msg: Message;
  expertMode: boolean;
  onRetry: (question: string) => void;
  onFeedback: (msgId: string, rating: "up" | "down") => void;
}) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(msg.content);
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch { /* blocked */ }
  };

  if (msg.role === "user") {
    return (
      <div className="anim-in" style={{ display: "flex", flexDirection: "column", alignItems: "flex-end", marginBottom: 22, gap: 5 }}>
        {msg.attachedFiles && msg.attachedFiles.length > 0 && (
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", justifyContent: "flex-end" }}>
            {msg.attachedFiles.map((f, i) => (
              <span key={i} style={{
                display: "inline-flex", alignItems: "center", gap: 5,
                fontSize: 11.5, padding: "4px 10px", borderRadius: 7,
                background: "var(--surface-2)", color: "var(--text-muted)",
                border: "1px solid var(--border-soft)",
              }}>
                <Icon.File /> {f}
              </span>
            ))}
          </div>
        )}
        <div style={{
          maxWidth: "78%", padding: "11px 16px",
          background: "var(--accent-dim)",
          border: "1px solid rgba(249,115,22,0.22)",
          borderRadius: "var(--radius) var(--radius) 4px var(--radius)",
          fontSize: 14.5, lineHeight: 1.6, whiteSpace: "pre-wrap",
        }}>{msg.content}</div>
      </div>
    );
  }

  if (msg.loading) {
    return (
      <div className="anim-in" style={{ display: "flex", gap: 12, marginBottom: 22, alignItems: "flex-start" }}>
        <Avatar />
        <div style={{ paddingTop: 5, display: "flex", gap: 5, alignItems: "center" }}>
          {[0, 1, 2].map(i => (
            <div key={i} style={{
              width: 6, height: 6, borderRadius: "50%", background: "var(--accent)",
              animation: `pulse 1.2s ease-in-out ${i * 0.2}s infinite`,
            }} />
          ))}
          <span style={{ fontSize: 12.5, color: "var(--text-dim)", marginLeft: 6 }}>
            Retrieving verified data...
          </span>
        </div>
      </div>
    );
  }

  return (
    <div className="anim-in" style={{ display: "flex", gap: 12, marginBottom: 30, alignItems: "flex-start" }}>
      <Avatar />
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 7, flexWrap: "wrap" }}>
          <span style={{ fontWeight: 700, fontSize: 13.5 }}>Saksham</span>
          {msg.grounded !== undefined && !msg.error && (
            <Badge grounded={msg.grounded} score={msg.check?.score} />
          )}
          {msg.language && msg.language !== "en" && (
            <span style={{
              fontSize: 10.5, color: "var(--text-dim)", fontFamily: "var(--mono)",
              padding: "2px 6px", border: "1px solid var(--border-soft)", borderRadius: 5,
            }}>{msg.language.toUpperCase()}</span>
          )}
        </div>

        {msg.error ? (
          <div style={{
            padding: "12px 15px", background: "var(--red-dim)",
            border: "1px solid rgba(220,38,38,0.2)", borderRadius: "var(--radius-sm)",
            fontSize: 13.5, display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap",
          }}>
            <span>{msg.content}</span>
            {msg.question && (
              <button onClick={() => onRetry(msg.question!)} style={{
                padding: "5px 13px", borderRadius: 7, fontSize: 12.5, fontWeight: 600,
                background: "var(--surface)", color: "var(--text)",
                border: "1px solid var(--border)",
              }}>Retry</button>
            )}
          </div>
        ) : (
          <>
            <div className="markdown-body" style={{ fontSize: 14.5 }}>
              <ReactMarkdown remarkPlugins={[remarkGfm]}>{msg.content}</ReactMarkdown>
            </div>

            {msg.sources && msg.sources.length > 0 && <SourcesRow sources={msg.sources} />}
            {expertMode && msg.check && <VerificationPanel check={msg.check} />}

            {/* ── Per-response actions: copy / retry / thumbs ── */}
            <div style={{ marginTop: 10, display: "flex", gap: 6, flexWrap: "wrap" }}>
              <ActionBtn onClick={handleCopy} active={copied} title="Copy answer">
                {copied ? <Icon.Check /> : <Icon.Copy />} {copied ? "Copied" : "Copy"}
              </ActionBtn>
              {msg.question && (
                <ActionBtn onClick={() => onRetry(msg.question!)} title="Ask this question again">
                  <Icon.Retry /> Retry
                </ActionBtn>
              )}
              <ActionBtn
                onClick={() => onFeedback(msg.id, "up")}
                active={msg.feedback === "up"}
                title="Good answer"
              >
                <Icon.ThumbUp filled={msg.feedback === "up"} />
              </ActionBtn>
              <ActionBtn
                onClick={() => onFeedback(msg.id, "down")}
                active={msg.feedback === "down"}
                title="Bad answer"
              >
                <Icon.ThumbDown filled={msg.feedback === "down"} />
              </ActionBtn>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

/* ────────────────────────────────────────────────────────────
   Welcome hero
──────────────────────────────────────────────────────────── */

const SUGGESTIONS = [
  { title: "Employment profile", prompt: "What is the employment profile of Khar West?" },
  { title: "Government schemes", prompt: "Which government schemes help unemployed youth start a business?" },
  { title: "Training institutes", prompt: "Which institutes offer beauty courses in H-West?" },
  { title: "Candidate insights", prompt: "How many unemployed candidates are there in Khar West?" },
];

function WelcomeHero({ onPick }: { onPick: (p: string) => void }) {
  return (
    <div className="anim-in" style={{
      display: "flex", flexDirection: "column", alignItems: "center",
      justifyContent: "center", flex: 1, padding: "40px 24px", textAlign: "center",
    }}>
      <div style={{ marginBottom: 18 }}><Avatar size={52} /></div>
      <h1 style={{ fontSize: 27, fontWeight: 700, letterSpacing: "-0.02em", marginBottom: 8 }}>
        Namaskar, I am Saksham
      </h1>
      <p style={{
        fontSize: 14.5, color: "var(--text-muted)", maxWidth: 470,
        lineHeight: 1.65, marginBottom: 32,
      }}>
        Your H/West Ward livelihood assistant — grounded in verified survey data from
        Bandra West, Khar West, Santacruz West, and Juhu.
      </p>
      <div style={{
        display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(215px, 1fr))",
        gap: 10, width: "100%", maxWidth: 550,
      }}>
        {SUGGESTIONS.map((s, i) => (
          <button key={i} onClick={() => onPick(s.prompt)} style={{
            display: "flex", flexDirection: "column", alignItems: "flex-start",
            gap: 6, padding: "14px 15px", textAlign: "left",
            background: "var(--surface)", border: "1px solid var(--border-soft)",
            borderRadius: "var(--radius)", transition: "all 0.15s", boxShadow: "var(--shadow)",
          }}
            onMouseEnter={e => { e.currentTarget.style.borderColor = "rgba(249,115,22,0.45)"; }}
            onMouseLeave={e => { e.currentTarget.style.borderColor = "var(--border-soft)"; }}
          >
            <span style={{ fontSize: 13, fontWeight: 700, color: "var(--accent)" }}>{s.title}</span>
            <span style={{ fontSize: 12.5, color: "var(--text-muted)", lineHeight: 1.45 }}>{s.prompt}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

/* ────────────────────────────────────────────────────────────
   Sidebar
──────────────────────────────────────────────────────────── */

function Sidebar({
  ws, visible, onNewChat, onNewProject, onSelectChat, onDeleteChat, onDeleteProject,
}: {
  ws: Workspace;
  visible: boolean;
  onNewChat: (projectId: string | null) => void;
  onNewProject: () => void;
  onSelectChat: (id: string) => void;
  onDeleteChat: (id: string) => void;
  onDeleteProject: (id: string) => void;
}) {
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  if (!visible) return null;

  const standalone = ws.chats.filter(c => !c.projectId).sort((a, b) => b.createdAt - a.createdAt);

  const chatRow = (c: Chat) => (
    <div key={c.id}
      onClick={() => onSelectChat(c.id)}
      style={{
        display: "flex", alignItems: "center", gap: 8, padding: "7px 10px",
        borderRadius: 8, cursor: "pointer", fontSize: 13,
        background: ws.activeChatId === c.id ? "var(--surface-3)" : "transparent",
        color: ws.activeChatId === c.id ? "var(--text)" : "var(--text-muted)",
        transition: "background 0.12s", position: "relative",
      }}
      onMouseEnter={e => { if (ws.activeChatId !== c.id) e.currentTarget.style.background = "var(--surface-2)"; (e.currentTarget.querySelector(".del") as HTMLElement).style.opacity = "1"; }}
      onMouseLeave={e => { if (ws.activeChatId !== c.id) e.currentTarget.style.background = "transparent"; (e.currentTarget.querySelector(".del") as HTMLElement).style.opacity = "0"; }}
    >
      <Icon.Chat />
      <span style={{ flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
        {c.title}
      </span>
      <button className="del"
        onClick={e => { e.stopPropagation(); onDeleteChat(c.id); }}
        title="Delete chat"
        style={{
          opacity: 0, background: "transparent", border: "none",
          color: "var(--text-dim)", padding: 2, transition: "opacity 0.12s",
        }}
      ><Icon.Trash /></button>
    </div>
  );

  return (
    <aside style={{
      width: 250, flexShrink: 0, height: "100vh",
      background: "var(--sidebar-bg)", borderRight: "1px solid var(--border-soft)",
      display: "flex", flexDirection: "column", padding: "14px 10px",
      overflowY: "auto",
    }}>
      {/* New chat */}
      <button onClick={() => onNewChat(null)} style={{
        display: "flex", alignItems: "center", gap: 8, padding: "9px 12px",
        borderRadius: 9, fontSize: 13, fontWeight: 600,
        background: "var(--surface)", color: "var(--text)",
        border: "1px solid var(--border)", marginBottom: 6,
        boxShadow: "var(--shadow)", transition: "all 0.15s",
      }}
        onMouseEnter={e => { e.currentTarget.style.borderColor = "rgba(249,115,22,0.4)"; }}
        onMouseLeave={e => { e.currentTarget.style.borderColor = "var(--border)"; }}
      >
        <Icon.Plus /> New chat
      </button>

      {/* New project */}
      <button onClick={onNewProject} style={{
        display: "flex", alignItems: "center", gap: 8, padding: "8px 12px",
        borderRadius: 9, fontSize: 12.5, fontWeight: 500,
        background: "transparent", color: "var(--text-muted)",
        border: "none", marginBottom: 14,
      }}>
        <Icon.Folder /> New project
      </button>

      {/* Projects */}
      {ws.projects.length > 0 && (
        <div style={{ marginBottom: 12 }}>
          <div style={{
            fontSize: 10.5, fontWeight: 700, color: "var(--text-dim)",
            letterSpacing: "0.08em", textTransform: "uppercase",
            padding: "0 10px", marginBottom: 6,
          }}>Projects</div>
          {ws.projects.map(p => {
            const projChats = ws.chats.filter(c => c.projectId === p.id).sort((a, b) => b.createdAt - a.createdAt);
            const isOpen = expanded[p.id] ?? true;
            return (
              <div key={p.id} style={{ marginBottom: 4 }}>
                <div
                  onClick={() => setExpanded(prev => ({ ...prev, [p.id]: !isOpen }))}
                  style={{
                    display: "flex", alignItems: "center", gap: 7, padding: "7px 10px",
                    borderRadius: 8, cursor: "pointer", fontSize: 13, fontWeight: 600,
                    color: "var(--text)",
                  }}
                  onMouseEnter={e => { (e.currentTarget.querySelector(".pdel") as HTMLElement).style.opacity = "1"; }}
                  onMouseLeave={e => { (e.currentTarget.querySelector(".pdel") as HTMLElement).style.opacity = "0"; }}
                >
                  <Icon.Chevron open={isOpen} />
                  <Icon.Folder />
                  <span style={{ flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{p.name}</span>
                  <button className="pdel"
                    onClick={e => { e.stopPropagation(); onDeleteProject(p.id); }}
                    title="Delete project"
                    style={{ opacity: 0, background: "transparent", border: "none", color: "var(--text-dim)", padding: 2, transition: "opacity 0.12s" }}
                  ><Icon.Trash /></button>
                </div>
                {isOpen && (
                  <div style={{ paddingLeft: 14 }}>
                    {projChats.map(chatRow)}
                    <button onClick={() => onNewChat(p.id)} style={{
                      display: "flex", alignItems: "center", gap: 7, padding: "6px 10px",
                      borderRadius: 8, fontSize: 12, background: "transparent",
                      color: "var(--text-dim)", border: "none", width: "100%", textAlign: "left",
                    }}>
                      <Icon.Plus /> Add chat
                    </button>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* Standalone chats */}
      {standalone.length > 0 && (
        <div>
          <div style={{
            fontSize: 10.5, fontWeight: 700, color: "var(--text-dim)",
            letterSpacing: "0.08em", textTransform: "uppercase",
            padding: "0 10px", marginBottom: 6,
          }}>Chats</div>
          {standalone.map(chatRow)}
        </div>
      )}

      <div style={{ marginTop: "auto", padding: "12px 10px 4px", fontSize: 10.5, color: "var(--text-dim)", lineHeight: 1.5 }}>
        Saksham · H/West Ward<br />Sapio Analytica
      </div>
    </aside>
  );
}

/* ────────────────────────────────────────────────────────────
   Main page
──────────────────────────────────────────────────────────── */

export default function Home() {
  const [ws, setWs] = useState<Workspace>(EMPTY_WS);
  const [hydrated, setHydrated] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [expertMode, setExpertMode] = useState(false);
  const [attachedFiles, setAttachedFiles] = useState<{ name: string; content: string }[]>([]);
  const bottomRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const { listening, supported: voiceSupported, toggle: toggleVoice } =
    useVoiceInput(text => setInput(prev => (prev ? prev + " " : "") + text));

  /* ── hydrate from localStorage ── */
  useEffect(() => {
    setWs(loadWorkspace());
    setHydrated(true);
  }, []);

  /* ── persist + apply theme ── */
  useEffect(() => {
    if (!hydrated) return;
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(ws)); } catch { /* full */ }
    document.documentElement.setAttribute("data-theme", ws.theme);
  }, [ws, hydrated]);

  const activeChat = ws.chats.find(c => c.id === ws.activeChatId) ?? null;
  const messages = activeChat?.messages ?? [];

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length, loading]);

  /* ── workspace actions ── */
  const newChat = (projectId: string | null) => {
    const chat: Chat = { id: uuidv4(), title: "New chat", projectId, messages: [], createdAt: Date.now() };
    setWs(prev => ({ ...prev, chats: [...prev.chats, chat], activeChatId: chat.id }));
    setInput("");
    setAttachedFiles([]);
  };

  const newProject = () => {
    const name = window.prompt("Project name:");
    if (!name?.trim()) return;
    const project: Project = { id: uuidv4(), name: name.trim(), createdAt: Date.now() };
    setWs(prev => ({ ...prev, projects: [...prev.projects, project] }));
  };

  const deleteChat = (id: string) => {
    setWs(prev => ({
      ...prev,
      chats: prev.chats.filter(c => c.id !== id),
      activeChatId: prev.activeChatId === id ? null : prev.activeChatId,
    }));
  };

  const deleteProject = (id: string) => {
    if (!window.confirm("Delete this project and all its chats?")) return;
    setWs(prev => ({
      ...prev,
      projects: prev.projects.filter(p => p.id !== id),
      chats: prev.chats.filter(c => c.projectId !== id),
      activeChatId: prev.chats.find(c => c.id === prev.activeChatId)?.projectId === id ? null : prev.activeChatId,
    }));
  };

  const updateChat = (chatId: string, updater: (c: Chat) => Chat) => {
    setWs(prev => ({
      ...prev,
      chats: prev.chats.map(c => (c.id === chatId ? updater(c) : c)),
    }));
  };

  /* ── file attach ── */
  const handleFiles = async (files: FileList | null) => {
    if (!files) return;
    const TEXT_TYPES = [".txt", ".md", ".csv", ".json"];
    const additions: { name: string; content: string }[] = [];
    for (const f of Array.from(files)) {
      const ext = f.name.slice(f.name.lastIndexOf(".")).toLowerCase();
      if (!TEXT_TYPES.includes(ext)) {
        window.alert(`${f.name}: only .txt, .md, .csv, .json files are supported for now.`);
        continue;
      }
      if (f.size > 100_000) {
        window.alert(`${f.name}: file too large (max 100 KB).`);
        continue;
      }
      const content = await f.text();
      additions.push({ name: f.name, content });
    }
    setAttachedFiles(prev => [...prev, ...additions]);
    if (fileInputRef.current) fileInputRef.current.value = "";
  };

  /* ── send ── */
  const sendMessage = useCallback(async (overrideText?: string) => {
    const text = (overrideText ?? input).trim();
    if (!text || loading) return;

    // Ensure there is an active chat
    let chatId = ws.activeChatId;
    if (!chatId || !ws.chats.some(c => c.id === chatId)) {
      const chat: Chat = { id: uuidv4(), title: "New chat", projectId: null, messages: [], createdAt: Date.now() };
      chatId = chat.id;
      setWs(prev => ({ ...prev, chats: [...prev.chats, chat], activeChatId: chat.id }));
    }
    const cid = chatId;

    // Compose payload — file contents appended as context
    const fileBlock = attachedFiles.length
      ? "\n\n[Attached file content]\n" + attachedFiles.map(f => `--- ${f.name} ---\n${f.content}`).join("\n")
      : "";
    const payloadMessage = text + fileBlock;

    const userMsg: Message = {
      id: uuidv4(), role: "user", content: text,
      attachedFiles: attachedFiles.map(f => f.name),
    };
    const loadingMsg: Message = { id: "loading", role: "assistant", content: "", loading: true };

    updateChat(cid, c => ({
      ...c,
      title: c.messages.length === 0 ? text.slice(0, 42) + (text.length > 42 ? "..." : "") : c.title,
      messages: [...c.messages, userMsg, loadingMsg],
    }));

    setInput("");
    setAttachedFiles([]);
    if (textareaRef.current) textareaRef.current.style.height = "auto";
    setLoading(true);

    try {
      const res = await fetch(`${GATEWAY}/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: payloadMessage, session_id: cid, top_k: 5 }),
      });
      if (!res.ok) throw new Error(`Gateway ${res.status}`);
      const data = await res.json();

      const assistantMsg: Message = {
        id: uuidv4(), role: "assistant",
        content: data.answer ?? "I could not generate a response. Please try again.",
        sources: data.sources ?? [],
        grounded: data.grounded ?? false,
        check: data.check,
        language: data.language,
        feedback: null,
        question: text,
      };
      updateChat(cid, c => ({
        ...c, messages: [...c.messages.filter(m => m.id !== "loading"), assistantMsg],
      }));
    } catch {
      const errorMsg: Message = {
        id: uuidv4(), role: "assistant",
        content: "Could not reach the Saksham gateway. Check that backend services are running.",
        error: true, question: text,
      };
      updateChat(cid, c => ({
        ...c, messages: [...c.messages.filter(m => m.id !== "loading"), errorMsg],
      }));
    } finally {
      setLoading(false);
      textareaRef.current?.focus();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [input, loading, ws.activeChatId, ws.chats, attachedFiles]);

  /* ── retry ── */
  const handleRetry = (question: string) => sendMessage(question);

  /* ── feedback (thumbs) ── */
  const handleFeedback = (msgId: string, rating: "up" | "down") => {
    if (!activeChat) return;
    const current = activeChat.messages.find(m => m.id === msgId);
    const newRating = current?.feedback === rating ? null : rating;
    updateChat(activeChat.id, c => ({
      ...c,
      messages: c.messages.map(m => (m.id === msgId ? { ...m, feedback: newRating } : m)),
    }));
    // Fire-and-forget to gateway /feedback (silently ignored if endpoint absent)
    if (newRating) {
      fetch(`${GATEWAY}/feedback`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: activeChat.id, message_id: msgId, rating: newRating }),
      }).catch(() => { /* endpoint may not exist yet */ });
    }
  };

  const handleInputChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setInput(e.target.value);
    const el = e.target;
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 140) + "px";
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  };

  if (!hydrated) return null;

  return (
    <div style={{ display: "flex", height: "100vh", overflow: "hidden" }}>

      {/* ── Sidebar ── */}
      <Sidebar
        ws={ws}
        visible={sidebarOpen}
        onNewChat={newChat}
        onNewProject={newProject}
        onSelectChat={id => setWs(prev => ({ ...prev, activeChatId: id }))}
        onDeleteChat={deleteChat}
        onDeleteProject={deleteProject}
      />

      {/* ── Main column ── */}
      <div style={{ flex: 1, display: "flex", flexDirection: "column", minWidth: 0, minHeight: 0 }}>

        {/* Header */}
        <header style={{
          display: "flex", alignItems: "center", justifyContent: "space-between",
          padding: "11px 20px", borderBottom: "1px solid var(--border-soft)",
          background: "var(--bg)", position: "sticky", top: 0, zIndex: 30,
        }}>
          <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
            <button onClick={() => setSidebarOpen(o => !o)} title="Toggle sidebar" style={{
              background: "transparent", border: "none", color: "var(--text-muted)",
              padding: 6, borderRadius: 7, display: "flex",
            }}><Icon.Menu /></button>
            <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
              <Avatar size={30} />
              <div>
                <div style={{ fontWeight: 700, fontSize: 14.5, letterSpacing: "-0.01em" }}>
                  {activeChat ? activeChat.title : "Saksham"}
                </div>
                <div style={{ fontSize: 10.5, color: "var(--text-muted)" }}>
                  H/West Ward &middot; Mumbai Suburban
                </div>
              </div>
            </div>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <button
              onClick={() => setWs(prev => ({ ...prev, theme: prev.theme === "light" ? "dark" : "light" }))}
              title="Toggle theme"
              style={{
                display: "flex", alignItems: "center", padding: 8, borderRadius: 9,
                background: "transparent", color: "var(--text-muted)",
                border: "1px solid var(--border)",
              }}
            >
              {ws.theme === "light" ? <Icon.Moon /> : <Icon.Sun />}
            </button>
            <button
              onClick={() => setExpertMode(e => !e)}
              style={{
                display: "flex", alignItems: "center", gap: 6,
                padding: "7px 13px", borderRadius: 9, fontSize: 12.5, fontWeight: 600,
                background: expertMode ? "var(--accent-dim)" : "transparent",
                color: expertMode ? "var(--accent)" : "var(--text-muted)",
                border: `1px solid ${expertMode ? "rgba(249,115,22,0.4)" : "var(--border)"}`,
                transition: "all 0.15s",
              }}
            >
              <Icon.Shield /> Expert mode
            </button>
          </div>
        </header>

        {/* Body */}
        {activeChat && messages.length > 0 ? (
          <div style={{ flex: 1, overflowY: "auto", minHeight: 0, padding: "26px 24px 8px", maxWidth: 860, width: "100%", margin: "0 auto" }}>
            {messages.map(msg => (
              <MessageBubble
                key={msg.id}
                msg={msg}
                expertMode={expertMode}
                onRetry={handleRetry}
                onFeedback={handleFeedback}
              />
            ))}
            <div ref={bottomRef} />
          </div>
        ) : (
          <WelcomeHero onPick={p => sendMessage(p)} />
        )}

        {/* Composer */}
        <div style={{ padding: "10px 24px 20px", maxWidth: 860, width: "100%", margin: "0 auto" }}>

          {/* Attached files chips */}
          {attachedFiles.length > 0 && (
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 8 }}>
              {attachedFiles.map((f, i) => (
                <span key={i} style={{
                  display: "inline-flex", alignItems: "center", gap: 6,
                  fontSize: 12, padding: "5px 11px", borderRadius: 8,
                  background: "var(--surface-2)", color: "var(--text-muted)",
                  border: "1px solid var(--border-soft)",
                }}>
                  <Icon.File /> {f.name}
                  <button
                    onClick={() => setAttachedFiles(prev => prev.filter((_, j) => j !== i))}
                    style={{ background: "transparent", border: "none", color: "var(--text-dim)", padding: 0, fontSize: 14, lineHeight: 1 }}
                  >&times;</button>
                </span>
              ))}
            </div>
          )}

          <div style={{
            display: "flex", alignItems: "flex-end", gap: 8,
            background: "var(--surface)", border: "1px solid var(--border)",
            borderRadius: "var(--radius-lg)", padding: "12px 12px 12px 16px",
            boxShadow: "var(--shadow-lg)",
          }}>
            {/* File attach */}
            <input
              ref={fileInputRef} type="file" multiple accept=".txt,.md,.csv,.json"
              style={{ display: "none" }}
              onChange={e => handleFiles(e.target.files)}
            />
            <button
              onClick={() => fileInputRef.current?.click()}
              title="Attach files (.txt .md .csv .json)"
              style={{
                width: 34, height: 34, borderRadius: 9, flexShrink: 0,
                background: "transparent", color: "var(--text-muted)",
                border: "1px solid var(--border)", display: "flex",
                alignItems: "center", justifyContent: "center",
              }}
            ><Icon.Paperclip /></button>

            <textarea
              ref={textareaRef}
              value={input}
              onChange={handleInputChange}
              onKeyDown={handleKeyDown}
              placeholder={listening ? "Listening..." : "Ask about skills, schemes, or employment in H/West Ward..."}
              rows={1}
              disabled={loading}
              style={{
                flex: 1, background: "transparent", border: "none",
                color: "var(--text)", fontSize: 14.5, lineHeight: 1.55,
                maxHeight: 140, overflowY: "auto",
                opacity: loading ? 0.5 : 1,
              }}
            />

            {/* Voice input */}
            {voiceSupported && (
              <button
                onClick={toggleVoice}
                title={listening ? "Stop listening" : "Voice input"}
                style={{
                  width: 34, height: 34, borderRadius: 9, flexShrink: 0,
                  background: listening ? "var(--red-dim)" : "transparent",
                  color: listening ? "var(--red)" : "var(--text-muted)",
                  border: `1px solid ${listening ? "rgba(220,38,38,0.4)" : "var(--border)"}`,
                  display: "flex", alignItems: "center", justifyContent: "center",
                  animation: listening ? "micPulse 1.4s ease-in-out infinite" : "none",
                }}
              ><Icon.Mic /></button>
            )}

            {/* Send */}
            <button
              onClick={() => sendMessage()}
              disabled={loading || !input.trim()}
              title="Send"
              style={{
                width: 36, height: 36, borderRadius: 10, flexShrink: 0,
                background: loading || !input.trim() ? "var(--surface-3)" : "var(--accent)",
                border: "none",
                cursor: loading || !input.trim() ? "not-allowed" : "pointer",
                display: "flex", alignItems: "center", justifyContent: "center",
                color: "#FFFFFF", transition: "background 0.15s",
              }}
            >
              {loading ? <Icon.Stop /> : <Icon.Send />}
            </button>
          </div>

          <div style={{ fontSize: 11, color: "var(--text-dim)", marginTop: 8, textAlign: "center" }}>
            All answers cite verified H/West data &middot; Recommendations require counsellor sign-off
          </div>
        </div>
      </div>
    </div>
  );
}