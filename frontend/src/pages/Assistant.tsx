import { useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useApp } from '../store/AppContext';
import { Icon } from '../components/Icons';
import MarkdownContent from '../components/MarkdownContent';
import { api, apiCache } from '../services/api';
import type { ChatMessage, ChatSession, ChatSourceItem } from '../types';

function createStarterMessage(username?: string, semester?: string): ChatMessage {
  const name = username ? ` ${username}` : '';
  const sem = semester ? ` for ${semester}` : '';
  return {
    id: 'welcome',
    role: 'assistant',
    content: `Hi${name}! I'm your KTU AI study assistant${sem}. Ask me anything about your syllabus, lecture notes, or previous year questions. Every answer is strictly grounded in verified academic materials.`,
    createdAt: new Date().toISOString(),
  };
}

export default function Assistant() {
  const { user, semester } = useApp();
  const userInitials = (user?.username || 'ST').slice(0, 2).toUpperCase();
  const [messages, setMessages] = useState<ChatMessage[]>(() => [createStarterMessage(user?.username, semester)]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [sessions, setSessions] = useState<ChatSession[]>(() => {
    const cached = apiCache.peek<{ sessions: ChatSession[]; total: number }>('chat_sessions');
    return cached?.sessions || [];
  });
  const [currentSessionId, setCurrentSessionId] = useState<string | null>(null);
  const currentSessionIdRef = useRef<string | null>(null);
  const [params] = useSearchParams();
  const bottom = useRef<HTMLDivElement>(null);
  const abortControllerRef = useRef<AbortController | null>(null);

  const isFetchingSessions = useRef(false);

  const [isSessionLoading, setIsSessionLoading] = useState(false);

  // Synchronize ref with currentSessionId to prevent closure race conditions
  useEffect(() => {
    currentSessionIdRef.current = currentSessionId;
  }, [currentSessionId]);

  // Auto-scroll on new messages or streamed tokens
  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: loading ? 'auto' : 'smooth' });
  }, [messages, loading]);

  // Handle URL query parameters (e.g. ?mode=explain or ?topic=...)
  useEffect(() => {
    if (params.get('mode') === 'explain') {
      setInput('Explain a KTU topic step by step: ');
    } else if (params.get('q')) {
      setInput(params.get('q') || '');
    } else if (params.get('topic')) {
      setInput(`Explain ${params.get('topic')}`);
    }
  }, [params]);

  // Load chat sessions on mount or when user authentication changes
  useEffect(() => {
    if (user) {
      loadSessions();
    } else {
      setSessions([]);
    }
  }, [user]);

  async function loadSessions() {
    if (isFetchingSessions.current) return;
    isFetchingSessions.current = true;
    try {
      const res = await api.chat.getSessions();
      setSessions(res.sessions || []);
    } catch {
      // Graceful fallback if backend is unauthenticated or initializing
    } finally {
      isFetchingSessions.current = false;
    }
  }

  function handleNewChat() {
    if (loading && abortControllerRef.current) {
      abortControllerRef.current.abort();
    }
    currentSessionIdRef.current = null;
    setCurrentSessionId(null);
    setMessages([createStarterMessage(user?.username, semester)]);
    setInput('');
    setLoading(false);
    setIsSessionLoading(false);
  }

  async function handleSelectSession(session: ChatSession) {
    // Prevent redundant reload of active conversation
    if (session.id === currentSessionIdRef.current) return;

    if (loading && abortControllerRef.current) {
      abortControllerRef.current.abort();
    }

    currentSessionIdRef.current = session.id;
    setCurrentSessionId(session.id);

    // Check per-session message cache for instant display
    const cachedDetail = apiCache.peek<{
      id: string;
      title: string;
      messages: Array<{ id: string; session_id: string; role: 'user' | 'assistant'; content: string; created_at: string }>;
    }>(`chat_session_${session.id}`);

    if (cachedDetail?.messages) {
      // 1. Instant Cache Hit: Show messages immediately (0ms latency)
      setIsSessionLoading(false);
      if (cachedDetail.messages.length > 0) {
        setMessages(
          cachedDetail.messages.map((m) => ({
            id: m.id || crypto.randomUUID(),
            role: m.role,
            content: m.content,
            createdAt: m.created_at,
          }))
        );
      } else {
        setMessages([createStarterMessage(user?.username, semester)]);
      }

      // 2. Background Revalidation (SWR) without disruptive spinner
      api.chat.getSession(session.id).then((freshDetail) => {
        if (currentSessionIdRef.current === session.id && freshDetail.messages) {
          setMessages(
            freshDetail.messages.length > 0
              ? freshDetail.messages.map((m) => ({
                  id: m.id || crypto.randomUUID(),
                  role: m.role,
                  content: m.content,
                  createdAt: m.created_at,
                }))
              : [createStarterMessage(user?.username, semester)]
          );
        }
      }).catch(() => {});
      return;
    }

    // 3. Uncached: Show lightweight message skeleton and fetch
    setIsSessionLoading(true);
    try {
      const detail = await api.chat.getSession(session.id);
      if (currentSessionIdRef.current === session.id) {
        if (detail.messages && detail.messages.length > 0) {
          setMessages(
            detail.messages.map((m) => ({
              id: m.id || crypto.randomUUID(),
              role: m.role,
              content: m.content,
              createdAt: m.created_at,
            }))
          );
        } else {
          setMessages([createStarterMessage(user?.username, semester)]);
        }
      }
    } catch {
      if (currentSessionIdRef.current === session.id) {
        setMessages([
          {
            id: crypto.randomUUID(),
            role: 'assistant',
            content: 'Unable to load chat session messages. Please try again.',
            createdAt: new Date().toISOString(),
          },
        ]);
      }
    } finally {
      if (currentSessionIdRef.current === session.id) {
        setIsSessionLoading(false);
      }
    }
  }

  async function handleDeleteSession(e: React.MouseEvent, sessionId: string) {
    e.stopPropagation();
    try {
      api.chat.invalidateSession(sessionId);
      await api.chat.deleteSession(sessionId);
      setSessions((prev) => prev.filter((s) => s.id !== sessionId));
      if (currentSessionIdRef.current === sessionId) {
        handleNewChat();
      }
    } catch {
      // Ignore or log error
    }
  }

  async function send() {
    const text = input.trim();
    if (!text || loading) return;

    // 1. Immediately create and append stable user message
    const userMsg: ChatMessage = {
      id: crypto.randomUUID(),
      role: 'user',
      content: text,
      createdAt: new Date().toISOString(),
    };

    // 2. Immediately create temporary assistant message with generating state
    const assistantMsgId = crypto.randomUUID();
    const tempAssistantMsg: ChatMessage = {
      id: assistantMsgId,
      role: 'assistant',
      content: '',
      isGenerating: true,
      createdAt: new Date().toISOString(),
    };

    // Commit both messages immediately to active conversation state
    setMessages((prev) => [...prev, userMsg, tempAssistantMsg]);
    setInput('');
    setLoading(true);

    let accumulatedText = '';
    const abortController = new AbortController();
    abortControllerRef.current = abortController;

    // 3. Initiate streaming request
    await api.chat.streamMessage(
      {
        message: text,
        session_id: currentSessionIdRef.current,
      },
      (token: string, newSessionId: string) => {
        // 4. Update ONLY the assistant streaming message as tokens arrive
        accumulatedText += token;
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantMsgId
              ? { ...m, content: accumulatedText, isGenerating: false }
              : m
          )
        );

        if (newSessionId && !currentSessionIdRef.current) {
          currentSessionIdRef.current = newSessionId;
          setCurrentSessionId(newSessionId);
        }
      },
      (doneData: { session_id: string; sources: ChatSourceItem[] }) => {
        // 5. Finalize the assistant message on stream completion
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantMsgId
              ? {
                  ...m,
                  content: accumulatedText || 'Answer generated.',
                  sources: doneData.sources,
                  isGenerating: false,
                }
              : m
          )
        );
        if (doneData.session_id && currentSessionIdRef.current !== doneData.session_id) {
          currentSessionIdRef.current = doneData.session_id;
          setCurrentSessionId(doneData.session_id);
        }
        setLoading(false);

        // 6. Invalidate session cache and list cache
        if (doneData.session_id) {
          api.chat.invalidateSession(doneData.session_id);
        }
        apiCache.delete('chat_sessions');
        loadSessions();
      },
      (error: Error) => {
        // Graceful error handling: replace generating placeholder with clear error message
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantMsgId
              ? {
                  ...m,
                  content: `Error generating response: ${error.message || 'Please check your connection and try again.'}`,
                  isGenerating: false,
                }
              : m
          )
        );
        setLoading(false);
      },
      abortController.signal
    );
  }

  return (
    <div className="assistant-page">
      <div className="page-heading">
        <div>
          <span className="eyebrow">KTU AI · RAG ASSISTANT</span>
          <p>Grounded academic help for your KTU semester and subjects.</p>
        </div>
        <span className="rag-pill">
          <i /> RAG connected
        </span>
      </div>

      <div className="chat-layout">
        <aside className="chat-sidebar">
          <button className="new-chat-btn" onClick={handleNewChat}>
            <Icon name="plus" size={15} />
            <span>New Chat</span>
          </button>

          <div className="chat-sidebar-section">
            <h3>Previous Chats</h3>
            <div className="chat-sessions-list">
              {sessions.length === 0 ? (
                <div className="chat-sessions-empty">No previous chats</div>
              ) : (
                sessions.map((s) => (
                  <div
                    key={s.id}
                    role="button"
                    tabIndex={0}
                    className={`chat-session-item ${currentSessionId === s.id ? 'active' : ''}`}
                    onClick={() => handleSelectSession(s)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        handleSelectSession(s);
                      }
                    }}
                    title={s.title}
                  >
                    <Icon name="messageSquare" size={13} />
                    <span className="chat-session-title">{s.title || 'Untitled Chat'}</span>
                    <button
                      type="button"
                      className="chat-session-delete"
                      onClick={(e) => handleDeleteSession(e, s.id)}
                      title="Delete chat"
                    >
                      <Icon name="trash" size={12} />
                    </button>
                  </div>
                ))
              )}
            </div>
          </div>

          <div className="chat-note">
            <Icon name="shield" />
            <b>Source-grounded</b>
            <p>Answers include relevant KTU academic context retrieved via hybrid RAG.</p>
          </div>
        </aside>

        <section className="chat-panel">
          <div className="messages">
            {isSessionLoading ? (
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', minHeight: 180, color: 'var(--muted)', fontSize: 13, gap: 8 }}>
                <div style={{ width: 16, height: 16, borderRadius: '50%', border: '2px solid rgba(255,255,255,0.15)', borderTopColor: 'var(--blue)', animation: 'spin 0.8s linear infinite' }} />
                <span>Loading conversation...</span>
              </div>
            ) : (
              messages.map((m) => (
              <div className={`message ${m.role}`} key={m.id}>
                <div className="message-avatar">
                  {m.role === 'assistant' ? '✦' : userInitials}
                </div>
                <div>
                  {m.role === 'assistant' && m.isGenerating && !m.content ? (
                    <div className="typing">
                      <i />
                      <i />
                      <i />
                    </div>
                  ) : (
                    <>
                      <div className="message-bubble">
                        <MarkdownContent content={m.content} />
                      </div>
                      {m.sources?.length ? (
                        <div className="sources">
                          {m.sources.map((s, idx) => (
                            <span key={idx}>
                              ⌕ {s.title}
                              {s.module ? ` · ${s.module}` : ''}
                              {s.slide ? ` · slide ${s.slide}` : s.page ? ` · p.${s.page}` : ''}
                            </span>
                          ))}
                        </div>
                      ) : null}
                    </>
                  )}
                </div>
              </div>
            )))}
            <div ref={bottom} />
          </div>

          <div className="composer">
            <textarea
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault();
                  send();
                }
              }}
              placeholder="Ask anything about your KTU subjects..."
              rows={1}
            />
            <button className="round-send" onClick={send} disabled={loading || !input.trim()}>
              <Icon name="send" size={19} />
            </button>
          </div>
          <div className="composer-hint">
            Enter to send · Shift + Enter for a new line
          </div>
        </section>
      </div>
    </div>
  );
}
