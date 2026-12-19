import { useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useApp, type ActiveSubject } from '../store/AppContext';
import { Icon } from '../components/Icons';
import Chip from '../components/Chip';
import MarkdownContent from '../components/MarkdownContent';
import PageHeader from '../components/PageHeader';
import SubjectContext from '../components/SubjectContext';
import AiUnavailableNotice from '../components/AiUnavailableNotice';
import { api, apiCache } from '../services/api';
import {
  isDevDemoMode,
  getDevDemoChatParam,
  getDevDemoChatData,
  getDevDemoData,
} from '../mocks/demoDashboard';
import { getMockSubjects } from '../mocks/adaptiveFixtures';
import type { ChatMessage, ChatSession, ChatSourceItem, DashboardSummaryResponse } from '../types';

export default function Assistant() {
  const { user, activeSubject } = useApp();
  const [subjectOptions, setSubjectOptions] = useState<ActiveSubject[]>(() => {
    if (import.meta.env.DEV && isDevDemoMode()) {
      const d = getDevDemoData();
      if (d?.subjects?.length) {
        return d.subjects.map((s) => ({ id: s.subject_id, code: s.subject_code, name: s.subject_name }));
      }
      return getMockSubjects().items.map((s) => ({ id: s.id, code: s.code, name: s.name }));
    }
    return [];
  });
  const demoChatParam = import.meta.env.DEV && isDevDemoMode() ? getDevDemoChatParam() : null;
  const demoChatData = useMemo(() => {
    if (demoChatParam === '1' || demoChatParam === 'streaming' || demoChatParam === 'partial') {
      return getDevDemoChatData(demoChatParam);
    }
    return null;
  }, [demoChatParam]);

  const [messages, setMessages] = useState<ChatMessage[]>(() => demoChatData?.messages || []);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(
    demoChatParam === 'streaming' || demoChatParam === 'partial'
  );
  const [copiedMsgId, setCopiedMsgId] = useState<string | null>(null);
  const [isNearBottom, setIsNearBottom] = useState(true);
  const [isOffline, setIsOffline] = useState(() =>
    typeof navigator !== 'undefined' ? !navigator.onLine : false
  );
  const [aiError, setAiError] = useState<{ message: string; prompt: string } | null>(() => {
    if (import.meta.env.DEV && isDevDemoMode() && typeof window !== 'undefined') {
      const sp = new URLSearchParams(window.location.search);
      if (sp.get('ai_error') === '1') {
        return {
          message: 'Assistant is temporarily unavailable. Please check your connection and try again.',
          prompt: 'Explain deadlock prevention in operating systems',
        };
      }
    }
    return null;
  });
  const [chatsSheetOpen, setChatsSheetOpen] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const messagesContainerRef = useRef<HTMLDivElement>(null);
  const chatsSheetCloseRef = useRef<HTMLButtonElement>(null);
  const [sessions, setSessions] = useState<ChatSession[]>(() => {
    if (demoChatData) return demoChatData.sessions;
    const cached = apiCache.peek<{ sessions: ChatSession[]; total: number }>('chat_sessions');
    return cached?.sessions || [];
  });
  const [currentSessionId, setCurrentSessionId] = useState<string | null>(
    demoChatData?.sessions[0]?.id || null
  );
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

  // Auto-scroll only when user is within 80px of bottom
  useEffect(() => {
    if (!isNearBottom) return;
    bottom.current?.scrollIntoView({ behavior: loading ? 'auto' : 'smooth' });
  }, [messages, loading, isNearBottom]);

  // Auto-grow composer textarea up to 6 lines (~144px)
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 144)}px`;
  }, [input]);

  const handleMessagesScroll = () => {
    const el = messagesContainerRef.current;
    if (!el) return;
    const dist = el.scrollHeight - el.scrollTop - el.clientHeight;
    setIsNearBottom(dist <= 80);
  };

  const handleCopyMessage = (msgId: string, content: string) => {
    if (typeof navigator !== 'undefined' && navigator.clipboard) {
      navigator.clipboard.writeText(content).catch(() => {});
    }
    setCopiedMsgId(msgId);
    setTimeout(() => {
      setCopiedMsgId((cur) => (cur === msgId ? null : cur));
    }, 1500);
  };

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

  useEffect(() => {
    if (import.meta.env.DEV && isDevDemoMode()) return;
    let cancelled = false;
    api.academic
      .getSubjects()
      .then((res) => {
        if (cancelled) return;
        const list = (res.items || []).map((s) => ({ id: s.id, code: s.code, name: s.name }));
        setSubjectOptions(list);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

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
    setMessages([]);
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
        setMessages([]);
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
              : []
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
          setMessages([]);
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

  async function send(overridePrompt?: string) {
    const text = (typeof overridePrompt === 'string' ? overridePrompt : input).trim();
    if (!text || loading || !activeSubject) return;
    setAiError(null);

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
        // Remove empty placeholder and show calm inline retry notice
        setMessages((prev) => prev.filter((m) => m.id !== assistantMsgId || Boolean(m.content)));
        setAiError({
          message: error.message || 'Assistant is temporarily unavailable. Please check your connection and try again.',
          prompt: text,
        });
        setLoading(false);
      },
      abortController.signal
    );
  }

  useEffect(() => {
    const onOnline = () => setIsOffline(false);
    const onOffline = () => setIsOffline(true);
    window.addEventListener('online', onOnline);
    window.addEventListener('offline', onOffline);
    return () => {
      window.removeEventListener('online', onOnline);
      window.removeEventListener('offline', onOffline);
    };
  }, []);

  // Auto-grow composer textarea up to 6 lines
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    const maxHeight = 6 * 22 + 12;
    el.style.height = `${Math.min(el.scrollHeight, maxHeight)}px`;
  }, [input]);

  // Mobile Chats bottom sheet Esc + body scroll lock
  useEffect(() => {
    if (!chatsSheetOpen) return;
    document.body.style.overflow = 'hidden';
    const timer = setTimeout(() => chatsSheetCloseRef.current?.focus(), 10);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        setChatsSheetOpen(false);
      }
    };
    document.addEventListener('keydown', onKey);
    return () => {
      clearTimeout(timer);
      document.body.style.overflow = '';
      document.removeEventListener('keydown', onKey);
    };
  }, [chatsSheetOpen]);

  const starterChips = useMemo(() => {
    const summary =
      apiCache.peek<DashboardSummaryResponse>('dashboard_summary') ||
      (import.meta.env.DEV && isDevDemoMode() ? getDevDemoData().summary : null);
    const subjects = summary?.active_subjects || [];
    if (subjects.length === 0) {
      return [
        'Explain a syllabus topic',
        'Solve a previous question with me',
        'Derive a formula step by step',
      ];
    }
    const lowest = [...subjects].sort(
      (a, b) => (a.topics_covered ?? a.topics_studied ?? 0) - (b.topics_covered ?? b.topics_studied ?? 0)
    )[0];
    const chips: string[] = [];
    if (lowest) {
      chips.push(`Explain ${lowest.subject_name}`);
    }
    const weakRec = summary?.overview?.recommendations?.[0];
    if (weakRec) {
      chips.push(`Practice ${weakRec}`);
    }
    if (lowest?.subject_code) {
      chips.push(`Solve a ${lowest.subject_code} previous question with me`);
    }
    return chips.slice(0, 3);
  }, []);

  return (
    <div className="assistant-page">
      <PageHeader
        title="Assistant"
        description="Answers come from your KTU syllabus and papers."
        actions={
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            <SubjectContext subjects={subjectOptions} />
            {isOffline && (
              <span className="assistant-offline-chip">
                <Icon name="help" size={14} />
                <span>Offline</span>
              </span>
            )}
            <button
              type="button"
              className="outline-btn assistant-chats-trigger"
              onClick={() => setChatsSheetOpen(true)}
            >
              Chats
            </button>
          </div>
        }
      />

      {chatsSheetOpen && (
        <>
          <div
            className="drawer-scrim is-open"
            aria-hidden="true"
            onClick={() => setChatsSheetOpen(false)}
          />
          <div className="chats-bottom-sheet" role="dialog" aria-modal="true" aria-label="Chats">
            <div className="chats-sheet-head">
              <h3>Chats</h3>
              <button
                ref={chatsSheetCloseRef}
                type="button"
                className="ui-close-btn"
                aria-label="Close chats"
                onClick={() => setChatsSheetOpen(false)}
              >
                <Icon name="close" size={18} />
              </button>
            </div>
            <button
              type="button"
              className="outline-btn"
              style={{ width: '100%' }}
              onClick={() => {
                handleNewChat();
                setChatsSheetOpen(false);
              }}
            >
              New chat
            </button>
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
                    onClick={() => {
                      handleSelectSession(s);
                      setChatsSheetOpen(false);
                    }}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        handleSelectSession(s);
                        setChatsSheetOpen(false);
                      }
                    }}
                    title={s.title}
                  >
                    <Icon name="messageSquare" size={14} />
                    <span className="chat-session-title">{s.title || 'Untitled Chat'}</span>
                  </div>
                ))
              )}
            </div>
          </div>
        </>
      )}

      <div className="chat-layout">
        <aside className="chat-sidebar">
          <button type="button" className="outline-btn" style={{ width: '100%' }} onClick={handleNewChat}>
            New chat
          </button>

          <div className="chat-sidebar-section">
            <h3>Chats</h3>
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
                      aria-label={`Delete ${s.title || 'chat'}`}
                    >
                      <Icon name="trash" size={12} />
                    </button>
                  </div>
                ))
              )}
            </div>
          </div>
        </aside>

        <section className="chat-panel">
          <div
            className="messages"
            ref={messagesContainerRef}
            onScroll={handleMessagesScroll}
          >
            {isSessionLoading ? (
              <div className="assistant-loading-state">
                <span>Loading conversation...</span>
              </div>
            ) : messages.length === 0 ? (
              <div className="assistant-empty-state">
                <h2>What are you studying today?</h2>
                {!activeSubject ? (
                  <p className="assistant-subject-prompt" role="status" data-testid="assistant-no-subject-prompt">
                    Choose a subject above to start asking questions.
                  </p>
                ) : (
                  <div className="assistant-starter-chips">
                    {starterChips.map((chip) => (
                      <button
                        key={chip}
                        type="button"
                        className="assistant-starter-chip"
                        onClick={() => {
                          setInput(chip);
                          textareaRef.current?.focus();
                        }}
                      >
                        {chip}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            ) : (
              messages.map((m) => (
                <div className={`message ${m.role}`} key={m.id}>
                  {m.role === 'assistant' ? (
                    <div className="assistant-msg-col">
                      {m.isGenerating && !m.content ? (
                        <div
                          className="assistant-thinking"
                          role="status"
                          aria-live="polite"
                          aria-label="Assistant is thinking"
                        >
                          <span className="assistant-thinking-dots" aria-hidden="true">
                            <i />
                            <i />
                            <i />
                          </span>
                        </div>
                      ) : (
                        <>
                          <div className="assistant-msg-body">
                            <MarkdownContent content={m.content} />
                          </div>

                          {m.sources?.length ? (
                            <div className="assistant-sources-row">
                              <span className="assistant-sources-label">Sources</span>
                              <div className="assistant-sources-chips">
                                {m.sources.map((s, idx) => {
                                  const label = [
                                    s.title,
                                    s.module ? s.module : null,
                                    s.slide ? `slide ${s.slide}` : s.page ? `p.${s.page}` : null,
                                  ]
                                    .filter(Boolean)
                                    .join(' · ');
                                  const url = (s as { url?: string }).url;
                                  return url ? (
                                    <a
                                      key={idx}
                                      href={url}
                                      target="_blank"
                                      rel="noopener noreferrer"
                                      className="assistant-source-link"
                                    >
                                      <Chip>
                                        <Icon name="file" size={12} /> {label}
                                      </Chip>
                                    </a>
                                  ) : (
                                    <Chip key={idx}>
                                      <Icon name="file" size={12} /> {label}
                                    </Chip>
                                  );
                                })}
                              </div>
                            </div>
                          ) : null}

                          {!m.isGenerating && m.content && (
                            <div className="assistant-msg-actions">
                              <button
                                type="button"
                                className="assistant-copy-btn"
                                onClick={() => handleCopyMessage(m.id, m.content)}
                                aria-label="Copy response"
                              >
                                <Icon name={copiedMsgId === m.id ? 'checkMark' : 'copy'} size={13} />
                                <span aria-live="polite">
                                  {copiedMsgId === m.id ? 'Copied' : 'Copy'}
                                </span>
                              </button>
                            </div>
                          )}
                        </>
                      )}
                    </div>
                  ) : (
                    <div className="message-bubble">
                      <MarkdownContent content={m.content} />
                    </div>
                  )}
                </div>
              ))
            )}
            {aiError && (
              <div style={{ marginTop: 12 }}>
                <AiUnavailableNotice
                  message={aiError.message}
                  retrying={loading}
                  onTryAgain={() => {
                    send(aiError.prompt);
                  }}
                />
              </div>
            )}
            <div ref={bottom} />
          </div>
          <div className="sr-only" aria-live="polite">
            {!loading &&
            messages.length > 0 &&
            messages[messages.length - 1]?.role === 'assistant' &&
            !messages[messages.length - 1]?.isGenerating
              ? 'Response complete'
              : ''}
          </div>

          {!isNearBottom && messages.length > 0 && (
            <div className="assistant-jump-wrap">
              <button
                type="button"
                className="outline-btn assistant-jump-btn"
                onClick={() => {
                  setIsNearBottom(true);
                  bottom.current?.scrollIntoView({ behavior: 'smooth' });
                }}
              >
                Jump to latest
              </button>
            </div>
          )}

          <div className="composer">
            <textarea
              ref={textareaRef}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault();
                  if (!loading && activeSubject) send();
                }
              }}
              placeholder={
                activeSubject
                  ? 'Ask anything about your KTU subjects...'
                  : 'Choose a subject above before sending...'
              }
              rows={1}
            />
            {loading ? (
              <button
                type="button"
                className="round-send is-stop"
                onClick={() => abortControllerRef.current?.abort()}
                aria-label="Stop generating"
              >
                <span className="stop-square" aria-hidden="true" />
              </button>
            ) : (
              <button
                type="button"
                className="round-send"
                onClick={() => send()}
                disabled={!activeSubject || !input.trim()}
                aria-label="Send message"
              >
                <Icon name="send" size={18} />
              </button>
            )}
          </div>
          <div className="composer-hint">
            Enter to send · Shift + Enter for a new line
          </div>
        </section>
      </div>
    </div>
  );
}
