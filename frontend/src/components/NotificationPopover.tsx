import React, { useState, useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { useApp } from '../store/AppContext';
import { api, apiCache } from '../services/api';
import { Icon } from './Icons';
import Chip from './Chip';
import Skeleton from './Skeleton';
import { isDevDemoMode, getDevDemoNotifications } from '../mocks/demoDashboard';
import type { NotificationItem, NotificationListResponse } from '../types';

export default function NotificationPopover() {
  const { isAuthenticated } = useApp();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const popoverRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const bellBtnRef = useRef<HTMLButtonElement>(null);

  // Close on outside click or Escape, trap Tab inside popover
  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      if (popoverRef.current && !popoverRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        event.preventDefault();
        setOpen(false);
        bellBtnRef.current?.focus();
        return;
      }
      if (event.key === 'Tab' && panelRef.current) {
        const focusables = Array.from(
          panelRef.current.querySelectorAll<HTMLElement>(
            'a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])'
          )
        ).filter((el) => el.offsetParent !== null);
        if (focusables.length === 0) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        const active = document.activeElement as HTMLElement | null;
        if (event.shiftKey) {
          if (active === first || !active || !panelRef.current.contains(active)) {
            event.preventDefault();
            last.focus();
          }
        } else if (active === last || !active || !panelRef.current.contains(active)) {
          event.preventDefault();
          first.focus();
        }
      }
    }
    let focusTimer: ReturnType<typeof setTimeout> | undefined;
    if (open) {
      document.addEventListener('mousedown', handleClickOutside);
      document.addEventListener('keydown', handleKeyDown);
      focusTimer = setTimeout(() => {
        const first = panelRef.current?.querySelector<HTMLElement>(
          'a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])'
        );
        first?.focus();
      }, 10);
    }
    return () => {
      if (focusTimer) clearTimeout(focusTimer);
      document.removeEventListener('mousedown', handleClickOutside);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [open]);

  // Load notifications
  const loadNotifications = async (showLoading = false) => {
    if (!isAuthenticated) return;
    if (showLoading) setLoading(true);
    try {
      const res = await api.notifications.list(20);
      setNotifications(res.items || []);
      setUnreadCount(res.unread_count || 0);
    } catch {
      // Non-blocking fallback
    } finally {
      setLoading(false);
    }
  };

  // Initial load
  useEffect(() => {
    if (import.meta.env.DEV && isDevDemoMode()) {
      const demo = getDevDemoNotifications();
      setNotifications(demo.items);
      setUnreadCount(demo.unread_count);
      return;
    }
    if (!isAuthenticated) {
      setNotifications([]);
      setUnreadCount(0);
      return;
    }

    const cached = apiCache.peek<NotificationListResponse>('notifications_list');
    if (cached) {
      setNotifications(cached.items || []);
      setUnreadCount(cached.unread_count || 0);
    }
    loadNotifications(false);
  }, [isAuthenticated]);

  const handleToggle = () => {
    if (!open) {
      setOpen(true);
      if (!(import.meta.env.DEV && isDevDemoMode())) {
        loadNotifications(notifications.length === 0);
      }
    } else {
      setOpen(false);
    }
  };

  const handleItemClick = async (item: NotificationItem) => {
    if (!item.is_read) {
      // Optimistic update
      setNotifications((prev) =>
        prev.map((n) => (n.id === item.id ? { ...n, is_read: true } : n))
      );
      setUnreadCount((c) => Math.max(0, c - 1));
      api.notifications.markRead(item.id).catch(() => {});
    }
    setOpen(false);
    if (item.link) {
      navigate(item.link);
    }
  };

  const handleMarkAllRead = async () => {
    setNotifications((prev) => prev.map((n) => ({ ...n, is_read: true })));
    setUnreadCount(0);
    try {
      await api.notifications.markAllRead();
    } catch {
      // Non-blocking fallback
    }
  };

  const formatTime = (isoString: string) => {
    try {
      const date = new Date(isoString);
      const diffSec = Math.floor((Date.now() - date.getTime()) / 1000);
      if (diffSec < 60) return 'Just now';
      if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
      if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
      return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
    } catch {
      return '';
    }
  };

  return (
    <div className="notification-wrapper" ref={popoverRef} style={{ position: 'relative' }}>
      <button
        ref={bellBtnRef}
        type="button"
        className="icon-btn"
        aria-label={unreadCount > 0 ? `Alerts (${unreadCount} unread)` : 'Alerts'}
        aria-expanded={open}
        onClick={handleToggle}
        title="Alerts"
      >
        <Icon name="bell" size={17} />
        {unreadCount > 0 && (
          <span className="alerts-badge">{unreadCount > 99 ? '99+' : unreadCount}</span>
        )}
      </button>

      {open && (
        <div
          ref={panelRef}
          className="notification-popover"
          style={{
            position: 'absolute',
            top: 'calc(100% + 27px)',
            right: 0,
            width: 360,
            maxWidth: '90vw',
            background: 'var(--surface)',
            border: '1px solid var(--line)',
            borderRadius: 'var(--radius)',
            boxShadow: 'var(--shadow-menu)',
            zIndex: 1000,
            overflow: 'hidden',
            display: 'flex',
            flexDirection: 'column',
          }}
        >
          {/* Header */}
          <div
            style={{
              padding: '14px 16px',
              borderBottom: '1px solid var(--line)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              background: 'var(--surface)',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span style={{ fontWeight: 700, fontSize: 14, color: 'var(--text)' }}>
                Notifications
              </span>
              {unreadCount > 0 && <Chip>{unreadCount} new</Chip>}
            </div>
            {unreadCount > 0 && (
              <button
                type="button"
                onClick={handleMarkAllRead}
                style={{
                  background: 'none',
                  border: 'none',
                  color: 'var(--ink)',
                  fontSize: 12,
                  fontWeight: 600,
                  cursor: 'pointer',
                  padding: '2px 4px',
                }}
              >
                Mark all read
              </button>
            )}
          </div>

          {/* Body */}
          <div
            style={{
              maxHeight: 380,
              overflowY: 'auto',
              padding: '6px 0',
            }}
          >
            {loading ? (
              <div style={{ padding: 16, display: 'grid', gap: 12 }} aria-busy="true">
                <Skeleton width="100%" height={44} />
                <Skeleton width="100%" height={44} />
              </div>
            ) : notifications.length === 0 ? (
              <div
                style={{
                  padding: '40px 20px',
                  textAlign: 'center',
                  color: 'var(--muted)',
                }}
              >
                <div
                  style={{
                    width: 44,
                    height: 44,
                    borderRadius: '50%',
                    background: 'var(--line)',
                    display: 'grid',
                    placeItems: 'center',
                    margin: '0 auto 12px',
                    color: 'var(--muted)',
                  }}
                >
                  <Icon name="bell" size={20} />
                </div>
                <div style={{ fontWeight: 600, fontSize: 13, color: 'var(--text)', marginBottom: 4 }}>
                  No notifications yet
                </div>
                <div style={{ fontSize: 12 }}>
                  You're all caught up! Check back as you complete tasks and unlock badges.
                </div>
              </div>
            ) : (
              notifications.map((item) => {
                const isBadge = item.type === 'BADGE_UNLOCKED';
                const isDaily = item.type === 'DAILY_TASK_AVAILABLE';

                return (
                  <div
                    key={item.id}
                    onClick={() => handleItemClick(item)}
                    style={{
                      padding: '12px 16px',
                      display: 'flex',
                      alignItems: 'flex-start',
                      gap: 12,
                      cursor: 'pointer',
                      borderBottom: '1px solid var(--line)',
                      background: item.is_read
                        ? 'transparent'
                        : 'var(--tint)',
                      transition: 'background 0.15s ease',
                    }}
                    onMouseEnter={(e) => {
                      e.currentTarget.style.background = 'var(--bg)';
                    }}
                    onMouseLeave={(e) => {
                      e.currentTarget.style.background = item.is_read
                        ? 'transparent'
                        : 'var(--tint)';
                    }}
                  >
                    {/* Icon */}
                    <div
                      style={{
                        width: 34,
                        height: 34,
                        borderRadius: '50%',
                        display: 'grid',
                        placeItems: 'center',
                        flexShrink: 0,
                        background: isBadge
                          ? 'var(--warning-subtle)'
                          : 'var(--bg)',
                        color: isBadge ? 'var(--warning)' : 'var(--ink)',
                      }}
                    >
                      <Icon
                        name={isBadge ? 'award' : isDaily ? 'check' : 'bell'}
                        size={17}
                      />
                    </div>

                    {/* Content */}
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div
                        style={{
                          display: 'flex',
                          alignItems: 'flex-start',
                          justifyContent: 'space-between',
                          marginBottom: 3,
                          gap: 8,
                        }}
                      >
                        <span
                          style={{
                            fontWeight: item.is_read ? 600 : 700,
                            fontSize: 13,
                            color: 'var(--ink)',
                            display: '-webkit-box',
                            WebkitLineClamp: 2,
                            WebkitBoxOrient: 'vertical',
                            overflow: 'hidden',
                            lineHeight: 1.35,
                          }}
                        >
                          {item.title}
                        </span>
                        <span
                          style={{
                            fontSize: 12,
                            color: 'var(--muted)',
                            flexShrink: 0,
                            lineHeight: 1.35,
                          }}
                        >
                          {formatTime(item.created_at)}
                        </span>
                      </div>
                      <p
                        style={{
                          margin: 0,
                          fontSize: 12,
                          color: 'var(--muted)',
                          lineHeight: 1.4,
                          display: '-webkit-box',
                          WebkitLineClamp: 2,
                          WebkitBoxOrient: 'vertical',
                          overflow: 'hidden',
                        }}
                      >
                        {item.message}
                      </p>
                    </div>

                    {/* Unread indicator dot */}
                    {!item.is_read && (
                      <div
                        style={{
                          width: 7,
                          height: 7,
                          borderRadius: '50%',
                          background: 'var(--ink)',
                          flexShrink: 0,
                          marginTop: 6,
                        }}
                      />
                    )}
                  </div>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
}
