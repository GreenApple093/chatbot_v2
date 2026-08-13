import pathlib, os
os.chdir(r'C:\Users\RC\Desktop\API\saksham-chat')

page = r'''
"use client";

import { useState, useRef, useEffect } from "react";
import { v4 as uuidv4 } from "uuid";

const GATEWAY = process.env.NEXT_PUBLIC_GATEWAY_URL ?? "http://localhost:8000";
const SESSION_ID = uuidv4();

type Check = { grounded: boolean; unsupported: string[]; score: number };

type Message = {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources?: string[];
  grounded?: boolean;
  reasoning?: string;
  check?: Check;
  language?: string;
  loading?: boolean;
};

function GroundedBadge({ grounded, score }: { grounded: boolean; score?: number }) {
  if (grounded) {
    return (
      <span style={{
        fontSize: "11px", padding: "2px 8px", borderRadius: "99px",
        background: "rgba(34,197,94,0.12)", color: "var(--green)",
        border: "1px solid rgba(34,197,94,0.25)", fontWeight: 600,
      }}>
        {"✓ Verified"}{score !== undefined ?  · % : ""}
      </span>
    );
  }
  return (
    <span style={{
      fontSize: "11px", padding: "2px 8px", borderRadius: "99px",
      background: "rgba(239,68,68,0.12)", color: "var(--red)",
      border: "1px solid rgba(239,68,68,0.25)", fontWeight: 600,
    }}>
      {"⚠ Low confidence"}
    </span>
  );
}

function ExpertPanel({ reasoning, check }: { reasoning?: string; check?: Check }) {
  if (!reasoning && !check) return null;
  return (
    <div style={{
      marginTop: "10px", padding: "12px 14px",
      background: "var(--surface-2)", border: "1px solid var(--border)",
      borderRadius: "var(--radius)", fontSize: "13px",
    }}>
      <div style={{ color: "var(--text-muted)", fontWeight: 600, marginBottom: "8px", fontSize: "11px", textTransform: "uppercase", letterSpacing: "0.06em" }}>
        {"Expert Mode · Model Reasoning"}
      </div>
      {reasoning && (
        <div style={{ color: "#ccc", whiteSpace: "pre-wrap", marginBottom: check ? "10px" : 0 }}>
          {reasoning}
        </div>
      )}
      {check && (
        <div style={{ borderTop: reasoning ? "1px solid var(--border)" : "none", paddingTop: reasoning ? "10px" : 0 }}>
          <div style={{ color: "var(--text-muted)", fontSize: "11px", marginBottom: "4px" }}>
            {Judge verdict · score %}
          </div>
          {check.unsupported?.length > 0 && (
            <div style={{ color: "var(--red)", fontSize: "12px" }}>
              {"Unsupported claims: "}{check.unsupported.join("; ")}
            </div>
          )}
          {(!check.unsupported || check.unsupported.length === 0) && (
            <div style={{ color: "var(--green)", fontSize: "12px" }}>{"All claims grounded in retrieved sources."}</div>
          )}
        </div>
      )}
    </div>
  );
}

function MessageBubble({ msg, expertMode }: { msg: Message; expertMode: boolean }) {
  if (msg.role === "user") {
    return (
      <div style={{ display: "flex", justifyContent: "flex-end", marginBottom: "18px" }}>
        <div style={{
          maxWidth: "70%", padding: "10px 14px",
          background: "var(--accent-dim)", border: "1px solid rgba(249,115,22,0.25)",
          borderRadius: "var(--radius) var(--radius) 4px var(--radius)",
          color: "var(--text)", fontSize: "14px",
        }}>
          {msg.content}
        </div>
      </div>
    );
  }

  if (msg.loading) {
    return (
      <div style={{ display: "flex", gap: "10px", marginBottom: "18px", alignItems: "flex-start" }}>
        <div style={{
          width: "28px", height: "28px", borderRadius: "50%", flexShrink: 0, marginTop: "2px",
          background: "var(--accent)", display: "flex", alignItems: "center", justifyContent: "center",
          fontSize: "13px", fontWeight: 700, color: "#fff",
        }}>S</div>
        <div style={{ display: "flex", gap: "5px", alignItems: "center", paddingTop: "6px" }}>
          {[0, 1, 2].map(i => (
            <div key={i} style={{
              width: "6px", height: "6px", borderRadius: "50%",
              background: "var(--text-muted)",
              animation: pulse 1.2s ease-in-out s infinite,
            }} />
          ))}
        </div>
      </div>
    );
  }

  return (
    <div style={{ display: "flex", gap: "10px", marginBottom: "22px", alignItems: "flex-start" }}>
      <div style={{
        width: "28px", height: "28px", borderRadius: "50%", flexShrink: 0, marginTop: "2px",
        background: "var(--accent)", display: "flex", alignItems: "center", justifyContent: "center",
        fontSize: "13px", fontWeight: 700, color: "#fff",
      }}>S</div>
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ display: "flex", alignItems: "center", gap: "8px", marginBottom: "6px" }}>
          <span style={{ fontWeight: 600, fontSize: "13px" }}>Saksham</span>
          {msg.grounded !== undefined && (
            <GroundedBadge grounded={msg.grounded} score={msg.check?.score} />
          )}
          {msg.language && msg.language !== "en" && (
            <span style={{ fontSize: "11px", color: "var(--text-muted)" }}>{msg.language.toUpperCase()}</span>
          )}
        </div>
        <div style={{ color: "var(--text)", whiteSpace: "pre-wrap", lineHeight: 1.65 }}>
          {msg.content}
        </div>
        {msg.sources && msg.sources.length > 0 && (
          <div style={{ marginTop: "10px" }}>
            <div style={{ fontSize: "11px", color: "var(--text-muted)", marginBottom: "4px", fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.06em" }}>
              Sources
            </div>
            {msg.sources.map((s, i) => (
              <div key={i} style={{
                fontSize: "12px", color: "var(--text-muted)",
                padding: "3px 0", borderLeft: "2px solid var(--border)", paddingLeft: "8px", marginBottom: "2px",
              }}>
                {s}
              </div>
            ))}
          </div>
        )}
        {expertMode && (msg.reasoning || msg.check) && (
          <ExpertPanel reasoning={msg.reasoning} check={msg.check} />
        )}
      </div>
    </div>
  );
}

export default function Home() {
  const [messages, setMessages] = useState<Message[]>([
    {
      id: "welcome",
      role: "assistant",
      content: "Namaskar! I'm Saksham, your H/West Ward livelihood assistant.\n\nAsk me about skill courses, government schemes, employment opportunities, or area profiles for Bandra West, Khar West, Santacruz West, and Juhu.\n\nAll answers are grounded in verified H/West survey data.",
      grounded: true,
    }
  ]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [expertMode, setExpertMode] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  async function sendMessage() {
    const text = input.trim();
    if (!text || loading) return;
    const userMsg: Message = { id: uuidv4(), role: "user", content: text };
    const loadingMsg: Message = { id: "loading", role: "assistant", content: "", loading: true };
    setMessages(prev => [...prev, userMsg, loadingMsg]);
    setInput("");
    setLoading(true);
    try {
      const res = await fetch(${GATEWAY}/chat, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text, session_id: SESSION_ID, top_k: 5 }),
      });
      if (!res.ok) throw new Error(Gateway error );
      const data = await res.json();
      const assistantMsg: Message = {
        id: uuidv4(),
        role: "assistant",
        content: data.answer ?? "I could not generate a response. Please try again.",
        sources: data.sources ?? [],
        grounded: data.grounded ?? false,
        reasoning: data.reasoning,
        check: data.check,
        language: data.language,
      };
      setMessages(prev => [...prev.filter(m => m.id !== "loading"), assistantMsg]);
    } catch (err) {
      const errorMsg: Message = {
        id: uuidv4(),
        role: "assistant",
        content: "Could not reach the Saksham gateway. Please check that all backend services are running.",
        grounded: false,
      };
      setMessages(prev => [...prev.filter(m => m.id !== "loading"), errorMsg]);
    } finally {
      setLoading(false);
      textareaRef.current?.focus();
    }
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  }

  const suggestions = [
    "What skill courses are available in Santacruz West?",
    "Which government schemes help unemployed youth start a business?",
    "What is the employment profile of Khar West?",
    "Courses for a 10th-pass girl in Bandra West?",
  ];

  const showSuggestions = messages.length === 1;

  return (
    <>
      <style>{
        @keyframes pulse {
          0%, 100% { opacity: 0.3; transform: scale(0.85); }
          50% { opacity: 1; transform: scale(1); }
        }
        textarea:focus { outline: none; }
        textarea { resize: none; }
      }</style>
      <div style={{ display: "flex", flexDirection: "column", height: "100vh", maxWidth: "780px", margin: "0 auto" }}>
        <div style={{
          display: "flex", alignItems: "center", justifyContent: "space-between",
          padding: "14px 20px", borderBottom: "1px solid var(--border)",
          background: "var(--bg)", position: "sticky", top: 0, zIndex: 10,
        }}>
          <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
            <div style={{
              width: "32px", height: "32px", borderRadius: "50%",
              background: "var(--accent)", display: "flex", alignItems: "center",
              justifyContent: "center", fontWeight: 700, color: "#fff", fontSize: "14px",
            }}>S</div>
            <div>
              <div style={{ fontWeight: 700, fontSize: "15px" }}>Saksham</div>
              <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>{"H/West Ward · Mumbai Suburban"}</div>
            </div>
          </div>
          <button
            onClick={() => setExpertMode(e => !e)}
            style={{
              padding: "6px 14px", borderRadius: "var(--radius)", fontSize: "12px", fontWeight: 600,
              border: "1px solid var(--border)", cursor: "pointer",
              background: expertMode ? "var(--accent-dim)" : "transparent",
              color: expertMode ? "var(--accent)" : "var(--text-muted)",
              borderColor: expertMode ? "rgba(249,115,22,0.4)" : "var(--border)",
              transition: "all 0.15s",
            }}
          >
            {expertMode ? "Expert ON" : "Expert Mode"}
          </button>
        </div>
        <div style={{ flex: 1, overflowY: "auto", padding: "24px 20px 0" }}>
          {messages.map(msg => (
            <MessageBubble key={msg.id} msg={msg} expertMode={expertMode} />
          ))}
          {showSuggestions && (
            <div style={{ marginBottom: "24px" }}>
              <div style={{ fontSize: "12px", color: "var(--text-muted)", marginBottom: "10px" }}>Try asking</div>
              <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                {suggestions.map((s, i) => (
                  <button key={i} onClick={() => setInput(s)} style={{
                    textAlign: "left", padding: "9px 13px",
                    background: "var(--surface)", border: "1px solid var(--border)",
                    borderRadius: "var(--radius)", color: "var(--text)", fontSize: "13px",
                    cursor: "pointer", transition: "border-color 0.15s",
                  }}
                    onMouseEnter={e => (e.currentTarget.style.borderColor = "rgba(249,115,22,0.4)")}
                    onMouseLeave={e => (e.currentTarget.style.borderColor = "var(--border)")}
                  >
                    {s}
                  </button>
                ))}
              </div>
            </div>
          )}
          <div ref={bottomRef} />
        </div>
        <div style={{ padding: "16px 20px 20px", borderTop: "1px solid var(--border)", background: "var(--bg)" }}>
          <div style={{
            display: "flex", gap: "10px", alignItems: "flex-end",
            background: "var(--surface)", border: "1px solid var(--border)",
            borderRadius: "var(--radius)", padding: "10px 12px",
          }}>
            <textarea
              ref={textareaRef}
              value={input}
              onChange={e => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Ask about skills, schemes, or employment in H/West Ward..."
              rows={1}
              disabled={loading}
              style={{
                flex: 1, background: "transparent", border: "none",
                color: "var(--text)", fontSize: "14px", lineHeight: 1.5,
                maxHeight: "120px", overflowY: "auto",
                opacity: loading ? 0.5 : 1,
              }}
            />
            <button
              onClick={sendMessage}
              disabled={loading || !input.trim()}
              style={{
                width: "34px", height: "34px", borderRadius: "8px", flexShrink: 0,
                background: loading || !input.trim() ? "var(--surface-2)" : "var(--accent)",
                border: "none", cursor: loading || !input.trim() ? "not-allowed" : "pointer",
                display: "flex", alignItems: "center", justifyContent: "center",
                transition: "background 0.15s", fontSize: "16px", color: "#fff",
              }}
            >
              {loading ? "..." : "^"}
            </button>
          </div>
          <div style={{ fontSize: "11px", color: "var(--text-muted)", marginTop: "8px", textAlign: "center" }}>
            {"Enter to send · Shift+Enter for new line · All answers cite verified H/West data"}
          </div>
        </div>
      </div>
    </>
  );
}
'''.lstrip()

pathlib.Path('app/page.tsx').write_text(page, encoding='utf-8')
print('page.tsx written OK')
