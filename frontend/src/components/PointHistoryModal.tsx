import React, { useEffect, useRef, useState } from 'react';
import { useApp } from '../store/AppContext';
import { Icon } from './Icons';
import Skeleton from './Skeleton';
import { api } from '../services/api';
import { isDevDemoMode } from '../mocks/demoDashboard';
import type { PointHistoryItem } from '../types';

const DEMO_POINT_HISTORY: PointHistoryItem[] = [
  { id: 'dh-1', category: 'QUIZ', activity_label: 'Subject Practice Completed', description: 'CST401 · Constraint Satisfaction Problems', points: 25, running_balance: 420, created_at: new Date().toISOString() },
  { id: 'dh-2', category: 'TASK', activity_label: 'Daily Focus Completed', description: 'Module 3 · Arc Consistency review', points: 15, running_balance: 395, created_at: new Date(Date.now() - 3600 * 1000 * 5).toISOString() },
  { id: 'dh-3', category: 'QUIZ', activity_label: 'Knowledge Check Completed', description: 'MCN401 · HAZOP Risk Matrix', points: 20, running_balance: 380, created_at: new Date(Date.now() - 86400000).toISOString() },
  { id: 'dh-4', category: 'BADGE', activity_label: 'Badge Unlocked: Consistent Learner', description: '5-day study streak milestone', points: 50, running_balance: 360, created_at: new Date(Date.now() - 86400000).toISOString() },
  { id: 'dh-5', category: 'PYQ', activity_label: 'PYQ Paper Session', description: 'CST401 · May 2024 Regular', points: 30, running_balance: 310, created_at: new Date(Date.now() - 86400000 * 2).toISOString() },
  { id: 'dh-6', category: 'QUIZ', activity_label: 'Weak Topic Remediation', description: 'CSL411 · Intermediate Code Generation', points: 25, running_balance: 280, created_at: new Date(Date.now() - 86400000 * 3).toISOString() },
  { id: 'dh-7', category: 'TASK', activity_label: 'Daily Focus Completed', description: 'CET415 · EIA Screening & Scoping', points: 15, running_balance: 255, created_at: new Date(Date.now() - 86400000 * 4).toISOString() },
  { id: 'dh-8', category: 'STREAK', activity_label: 'Streak Bonus', description: '3 consecutive study days', points: 20, running_balance: 240, created_at: new Date(Date.now() - 86400000 * 5).toISOString() },
];

export default function PointHistoryModal() {
  const { pointHistoryOpen, setPointHistoryOpen, points: fallbackPoints } = useApp();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [transactions, setTransactions] = useState<PointHistoryItem[]>([]);
  const [currentPoints, setCurrentPoints] = useState<number>(fallbackPoints);
  const [totalCount, setTotalCount] = useState(0);
  const closeBtnRef = useRef<HTMLButtonElement>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!pointHistoryOpen) return;
    previousFocusRef.current = document.activeElement as HTMLElement | null;
    const timer = setTimeout(() => closeBtnRef.current?.focus(), 10);
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        setPointHistoryOpen(false);
        previousFocusRef.current?.focus();
        return;
      }
      if (e.key === 'Tab' && dialogRef.current) {
        const focusables = Array.from(
          dialogRef.current.querySelectorAll<HTMLElement>(
            'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
          )
        ).filter((el) => el.offsetParent !== null);
        if (focusables.length === 0) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        const active = document.activeElement as HTMLElement | null;
        if (e.shiftKey) {
          if (active === first || !active || !dialogRef.current.contains(active)) {
            e.preventDefault();
            last.focus();
          }
        } else if (active === last || !active || !dialogRef.current.contains(active)) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => {
      clearTimeout(timer);
      document.removeEventListener('keydown', onKeyDown);
      previousFocusRef.current?.focus();
    };
  }, [pointHistoryOpen, setPointHistoryOpen]);
  const [page, setPage] = useState(1);
  const pageSize = 15;

  useEffect(() => {
    if (pointHistoryOpen) {
      loadHistory(1);
    }
  }, [pointHistoryOpen]);

  const loadHistory = async (targetPage: number) => {
    if (import.meta.env.DEV && isDevDemoMode()) {
      setTransactions(DEMO_POINT_HISTORY);
      setTotalCount(DEMO_POINT_HISTORY.length);
      setCurrentPoints(420);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const offset = (targetPage - 1) * pageSize;
      const res = await api.gamification.pointHistory(pageSize, offset);
      setTransactions(res.transactions);
      setCurrentPoints(res.current_points);
      setTotalCount(res.total);
      setPage(targetPage);
    } catch (err: any) {
      setError(err?.message || 'Failed to load point history.');
    } finally {
      setLoading(false);
    }
  };

  if (!pointHistoryOpen) return null;

  const totalPages = Math.max(1, Math.ceil(totalCount / pageSize));

  // Group transactions by date heading (Today, Yesterday, or formatted date)
  const groupTransactions = (items: PointHistoryItem[]) => {
    const groups: { [key: string]: PointHistoryItem[] } = {};
    const today = new Date().toDateString();
    const yesterday = new Date(Date.now() - 86400000).toDateString();

    items.forEach((item) => {
      const d = new Date(item.created_at);
      const dateStr = d.toDateString();
      let label = dateStr;
      if (dateStr === today) {
        label = 'Today';
      } else if (dateStr === yesterday) {
        label = 'Yesterday';
      } else {
        label = d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
      }

      if (!groups[label]) {
        groups[label] = [];
      }
      groups[label].push(item);
    });

    return groups;
  };

  const grouped = groupTransactions(transactions);

  return (
    <div
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: 9999,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        padding: '16px',
        backgroundColor: 'var(--scrim)',
        backdropFilter: 'blur(8px)',
        WebkitBackdropFilter: 'blur(8px)',
      }}
      onClick={() => setPointHistoryOpen(false)}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-label="Point History"
        style={{
          width: '100%',
          maxWidth: '560px',
          maxHeight: '85vh',
          backgroundColor: 'var(--surface)',
          color: 'var(--ink)',
          borderRadius: '20px',
          border: '1px solid var(--line)',
          boxShadow: 'none',
          display: 'flex',
          flexDirection: 'column',
          overflow: 'hidden',
          animation: 'fadeIn 0.2s cubic-bezier(0.16, 1, 0.3, 1)',
        }}
        onClick={(e) => e.stopPropagation()}
      >
        {/* Modal Header */}
        <div
          style={{
            padding: '24px 24px 16px 24px',
            borderBottom: '1px solid var(--line)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
          }}
        >
          <div>
            <h2 style={{ margin: 0, fontSize: '1.25rem', fontWeight: 600, letterSpacing: '-0.02em' }}>
              Point history
            </h2>
            <p style={{ margin: '4px 0 0 0', fontSize: '0.85rem', color: 'var(--muted)' }}>
              Every point you've earned
            </p>
          </div>
          <button
            ref={closeBtnRef}
            type="button"
            className="ui-close-btn"
            onClick={() => setPointHistoryOpen(false)}
            aria-label="Close"
          >
            <Icon name="close" size={18} />
          </button>
        </div>

        {/* Hero Current Balance Card */}
        <div
          style={{
            margin: '16px 24px 12px 24px',
            padding: '16px 20px',
            borderRadius: '14px',
            background: 'var(--bg)',
            border: '1px solid var(--line)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
          }}
        >
          <div>
            <span style={{ fontSize: '0.8rem', textTransform: 'uppercase', letterSpacing: '0.05em', color: 'var(--muted)', fontWeight: 600 }}>
              Current Points
            </span>
            <div style={{ fontFamily: 'var(--font-serif)', fontSize: '1.75rem', fontWeight: 600, color: 'var(--ink)', marginTop: '2px', letterSpacing: '-0.02em' }}>
              {currentPoints.toLocaleString()} pts
            </div>
          </div>
          <div style={{ textAlign: 'right', fontSize: '0.8rem', color: 'var(--muted)' }}>
            <div>{totalCount} total events</div>
          </div>
        </div>

        {/* Scrollable Transaction List */}
        <div
          style={{
            flex: 1,
            overflowY: 'auto',
            padding: '8px 24px 16px 24px',
          }}
        >
          {loading ? (
            <div style={{ display: 'grid', gap: 12, padding: '12px 0' }} aria-busy="true">
              <Skeleton width="100%" height={48} />
              <Skeleton width="100%" height={48} />
              <Skeleton width="100%" height={48} />
            </div>
          ) : error ? (
            <div style={{ textAlign: 'center', padding: '30px 0', color: 'var(--danger)', fontSize: '0.9rem' }}>
              {error}
              <div style={{ marginTop: '12px' }}>
                <button
                  onClick={() => loadHistory(page)}
                  style={{
                    padding: '6px 14px',
                    borderRadius: '8px',
                    border: '1px solid var(--danger)',
                    background: 'transparent',
                    color: 'var(--danger)',
                    cursor: 'pointer',
                    fontSize: '0.85rem',
                  }}
                >
                  Retry
                </button>
              </div>
            </div>
          ) : transactions.length === 0 ? (
            <div style={{ textAlign: 'center', padding: '40px 0', color: 'var(--muted)' }}>
              <div style={{ fontWeight: 500, fontSize: '0.95rem' }}>No point transactions yet</div>
              <div style={{ fontSize: '0.8rem', marginTop: '4px' }}>
                Complete Daily Tasks, Knowledge Checks, or Exam Practice to earn points.
              </div>
            </div>
          ) : (
            Object.entries(grouped).map(([dateLabel, items]) => (
              <div key={dateLabel} style={{ marginBottom: '18px' }}>
                <div
                  style={{
                    fontSize: '0.75rem',
                    fontWeight: 600,
                    textTransform: 'uppercase',
                    letterSpacing: '0.06em',
                    color: 'var(--muted)',
                    marginBottom: '8px',
                    paddingLeft: '4px',
                  }}
                >
                  {dateLabel}
                </div>
                <div
                  style={{
                    display: 'flex',
                    flexDirection: 'column',
                    gap: '6px',
                  }}
                >
                  {items.map((tx) => (
                    <div
                      key={tx.id}
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        padding: '10px 14px',
                        borderRadius: '12px',
                        backgroundColor: 'var(--bg)',
                        border: '1px solid var(--line)',
                      }}
                    >
                      <div style={{ flex: 1, minWidth: 0, paddingRight: '12px' }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                          <span
                            style={{
                              fontWeight: 600,
                              fontSize: '0.9rem',
                              color: 'var(--ink)',
                            }}
                          >
                            {tx.activity_label}
                          </span>
                        </div>
                        <div
                          style={{
                            fontSize: '0.8rem',
                            color: 'var(--muted)',
                            marginTop: '2px',
                            whiteSpace: 'nowrap',
                            overflow: 'hidden',
                            textOverflow: 'ellipsis',
                          }}
                          title={tx.description}
                        >
                          {tx.description}
                        </div>
                        {tx.running_balance !== null && tx.running_balance !== undefined && (
                          <div
                            style={{
                              fontSize: '0.72rem',
                              color: 'var(--muted)',
                              marginTop: '2px',
                            }}
                          >
                            Balance: {tx.running_balance.toLocaleString()} pts
                          </div>
                        )}
                      </div>
                      <div style={{ textAlign: 'right', flexShrink: 0 }}>
                        <div
                          style={{
                            fontSize: '0.95rem',
                            fontWeight: 700,
                            color: tx.points >= 0 ? 'var(--success)' : 'var(--danger)',
                            letterSpacing: '-0.01em',
                          }}
                        >
                          {tx.points >= 0 ? `+${tx.points} pts` : `${tx.points} pts`}
                        </div>
                        <div
                          style={{
                            fontSize: '0.7rem',
                            color: 'var(--muted)',
                            marginTop: '2px',
                          }}
                        >
                          {new Date(tx.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            ))
          )}
        </div>

        {/* Modal Pagination Footer */}
        {totalCount > pageSize && (
          <div
            style={{
              padding: '12px 24px',
              borderTop: '1px solid var(--line)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              fontSize: '0.85rem',
            }}
          >
            <div style={{ color: 'var(--muted)' }}>
              Page {page} of {totalPages}
            </div>
            <div style={{ display: 'flex', gap: '8px' }}>
              <button
                disabled={page <= 1 || loading}
                onClick={() => loadHistory(page - 1)}
                style={{
                  padding: '6px 12px',
                  borderRadius: '8px',
                  border: '1px solid var(--line)',
                  background: 'transparent',
                  color: page <= 1 ? 'var(--muted)' : 'var(--ink)',
                  cursor: page <= 1 ? 'not-allowed' : 'pointer',
                  fontSize: '0.8rem',
                }}
              >
                Previous
              </button>
              <button
                disabled={page >= totalPages || loading}
                onClick={() => loadHistory(page + 1)}
                style={{
                  padding: '6px 12px',
                  borderRadius: '8px',
                  border: '1px solid var(--line)',
                  background: 'transparent',
                  color: page >= totalPages ? 'var(--muted)' : 'var(--ink)',
                  cursor: page >= totalPages ? 'not-allowed' : 'pointer',
                  fontSize: '0.8rem',
                }}
              >
                Next
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
