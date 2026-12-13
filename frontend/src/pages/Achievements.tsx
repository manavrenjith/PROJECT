import { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../store/AppContext';
import { Icon } from '../components/Icons';
import PageHeader from '../components/PageHeader';
import LoadingState from '../components/LoadingState';
import { api, apiCache } from '../services/api';
import type { BadgeItem, BadgesListResponse, ProgressOverview } from '../types';

export default function Achievements() {
  const { points, setPointHistoryOpen } = useApp();

  const cachedBadges = apiCache.peek<BadgesListResponse>('gamification_badges');
  const cachedOverview = apiCache.peek<ProgressOverview>('progress_overview');

  const [badges, setBadges] = useState<BadgeItem[]>(cachedBadges?.badges || []);
  const [totalUnlocked, setTotalUnlocked] = useState(cachedBadges?.total_unlocked || 0);
  const [overview, setOverview] = useState<ProgressOverview | null>(cachedOverview || null);
  const [loading, setLoading] = useState(!cachedBadges);

  useEffect(() => {
    loadData();
  }, []);

  async function loadData() {
    if (!apiCache.peek('gamification_badges')) {
      setLoading(true);
    }
    try {
      const [badgesRes, ovRes] = await Promise.allSettled([
        api.gamification.badges(),
        api.progress.overview(),
      ]);

      if (badgesRes.status === 'fulfilled') {
        setBadges(badgesRes.value.badges || []);
        setTotalUnlocked(badgesRes.value.total_unlocked || 0);
      }
      if (ovRes.status === 'fulfilled') {
        setOverview(ovRes.value);
      }
    } catch {
      // Offline fallback
    } finally {
      setLoading(false);
    }
  }

  function getBadgeColor(b: BadgeItem) {
    if (!b.unlocked) return 'var(--muted)';
    if (b.category === 'STREAK') return 'var(--warning)';
    if (b.category === 'COHORT') return 'var(--warning)';
    if (b.category === 'CURRICULUM') return 'var(--success)';
    return 'var(--accent)';
  }

  function getBadgeIconName(iconStr: string): string {
    const s = iconStr.toLowerCase();
    if (s.includes('flame')) return 'flame';
    if (s.includes('file') || s.includes('paper')) return 'file';
    if (s.includes('target')) return 'target';
    if (s.includes('trophy')) return 'trophy';
    if (s.includes('spark')) return 'spark';
    if (s.includes('compass') || s.includes('subject')) return 'subjects';
    if (s.includes('check')) return 'zap';
    return 'award';
  }

  return (
    <>
      <PageHeader
        title="Achievements"
      >
        <div style={{ display: 'flex', gap: 10 }}>
          <button
            onClick={() => setPointHistoryOpen(true)}
            className="outline-btn"
            style={{ display: 'inline-flex', alignItems: 'center', gap: 6, cursor: 'pointer' }}
          >
            <span style={{ color: 'var(--warning)' }}>✦</span>
            <span>Point History</span>
          </button>
          <Link to="/leaderboard" className="outline-btn" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <Icon name="trophy" size={15} />
            <span>Cohort Leaderboard</span>
          </Link>
        </div>
      </PageHeader>

      {/* Summary Cards */}
      <div className="achievement-summary">
        <div>
          <span className="big-number">{loading ? '...' : totalUnlocked}</span>
          <small>Badges Earned (of {badges.length || 10})</small>
        </div>
        <div>
          <span className="big-number">{loading ? '...' : overview?.topics_studied ?? 0}</span>
          <small>Syllabus Topics Studied</small>
        </div>
        <div onClick={() => setPointHistoryOpen(true)} style={{ cursor: 'pointer' }} title="Click to view Point History">
          <span className="big-number">✦ {loading ? '...' : points.toLocaleString()}</span>
          <small>Current Points</small>
        </div>
      </div>

      {loading ? (
        <LoadingState message="Loading server badge milestones..." subtext="Syncing with verified student ledger" />
      ) : (
        <div className="achievement-grid">
          {badges.map((b) => {
            const badgeColor = getBadgeColor(b);
            const iconName = getBadgeIconName(b.icon);

            return (
              <div
                className={`achievement-card ${b.unlocked ? 'unlocked' : ''}`}
                key={b.id}
                style={{
                  border: b.unlocked ? `1px solid ${badgeColor}40` : '1px solid var(--line)',
                  background: b.unlocked
                    ? `radial-gradient(circle at 100% 0%, ${badgeColor}12, transparent 60%), var(--panel2)`
                    : 'var(--panel)',
                }}
              >
                <div
                  className="badge-icon"
                  style={{
                    background: b.unlocked ? `${badgeColor}22` : 'var(--panel3)',
                    color: badgeColor,
                    border: b.unlocked ? `1px solid ${badgeColor}55` : '1px solid transparent',
                  }}
                >
                  <Icon name={iconName} size={24} />
                </div>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px', marginBottom: '4px' }}>
                    <h3 style={{ margin: 0, fontSize: 15, color: b.unlocked ? 'var(--text)' : 'var(--text-secondary)' }}>
                      {b.name}
                    </h3>
                    <span
                      style={{
                        fontSize: '10px',
                        padding: '2px 6px',
                        borderRadius: '4px',
                        fontWeight: 700,
                        textTransform: 'uppercase',
                        background: 'var(--surface)',
                    border: '1px solid var(--line)',
                        color: badgeColor,
                      }}
                    >
                      {b.rarity}
                    </span>
                  </div>

                  <p style={{ margin: '0 0 10px', fontSize: 12, color: 'var(--muted)', lineHeight: 1.45 }}>
                    {b.description}
                  </p>

                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', fontSize: 11, color: 'var(--muted)', marginBottom: 6 }}>
                    <span>{b.unlocked ? '✓ Unlocked' : `${Math.round(b.progress_pct)}% Complete`}</span>
                    {b.bonus_points > 0 && (
                      <span style={{ color: b.unlocked ? 'var(--warning)' : 'var(--muted)', fontWeight: 600 }}>
                        ✦ +{b.bonus_points}
                      </span>
                    )}
                  </div>

                  <div className="progress-bar-track">
                    <div
                      className="progress-bar-fill"
                      style={{
                        width: `${b.unlocked ? 100 : b.progress_pct}%`,
                        background: b.unlocked ? badgeColor : 'var(--line2)',
                      }}
                    />
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </>
  );
}
