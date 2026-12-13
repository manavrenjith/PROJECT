import { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../store/AppContext';
import { Icon } from '../components/Icons';
import Page from '../components/Page';
import PageHeader from '../components/PageHeader';
import StatMetricCard from '../components/StatMetricCard';
import { api, apiCache } from '../services/api';
import {
  isDevDemoMode,
  getDevDemoData,
  getDevDemoBadgesData,
  isDevDemoEmptyState,
  isDevDemoLoadingState,
  isDevDemoErrorState,
} from '../mocks/demoDashboard';
import ErrorState from '../components/ErrorState';
import EmptyState from '../components/EmptyState';
import Skeleton from '../components/Skeleton';
import type { BadgeItem, BadgesListResponse, ProgressOverview } from '../types';

export default function Achievements() {
  const { points, setPointHistoryOpen } = useApp();
  const demoEnabled = import.meta.env.DEV && isDevDemoMode();
  const demoLoading = import.meta.env.DEV && isDevDemoLoadingState();
  const demoError = import.meta.env.DEV && isDevDemoErrorState();
  const demoEmpty = import.meta.env.DEV && isDevDemoEmptyState();
  const demoBadges = demoEnabled && !demoEmpty && !demoLoading && !demoError ? getDevDemoBadgesData() : null;
  const demoOverview = demoEnabled && !demoEmpty && !demoLoading && !demoError ? getDevDemoData().overview : null;

  const [isNarrow, setIsNarrow] = useState<boolean>(() =>
    typeof window !== 'undefined' ? window.innerWidth <= 480 : false
  );

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const mq = window.matchMedia('(max-width: 480px)');
    const onChange = (e: MediaQueryListEvent) => setIsNarrow(e.matches);
    setIsNarrow(mq.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  const cachedBadges = apiCache.peek<BadgesListResponse>('gamification_badges');
  const cachedOverview = apiCache.peek<ProgressOverview>('progress_overview');

  const [badges, setBadges] = useState<BadgeItem[]>(
    demoLoading || demoError || demoEmpty ? [] : demoBadges?.badges || cachedBadges?.badges || []
  );
  const [totalUnlocked, setTotalUnlocked] = useState(
    demoLoading || demoError || demoEmpty ? 0 : demoBadges?.total_unlocked ?? cachedBadges?.total_unlocked ?? 0
  );
  const [overview, setOverview] = useState<ProgressOverview | null>(
    demoLoading || demoError || demoEmpty ? null : demoOverview || cachedOverview || null
  );
  const [loading, setLoading] = useState(demoLoading || (!demoError && !demoEmpty && !demoBadges && !cachedBadges));
  const [error, setError] = useState<string | null>(
    demoError ? "Couldn't load achievements." : null
  );

  useEffect(() => {
    if (demoEnabled || demoLoading || demoError || demoEmpty) return;
    loadData();
  }, [demoEnabled, demoLoading, demoError, demoEmpty]);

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

  function getBadgeIconName(iconStr: string): string {
    const s = (iconStr || '').toLowerCase();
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
    <Page>
      <PageHeader
        title="Achievements"
        actions={
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
            <button
              type="button"
              onClick={() => setPointHistoryOpen(true)}
              className="outline-btn"
              style={{ whiteSpace: 'nowrap' }}
            >
              Point history
            </button>
            <Link to="/leaderboard" className="outline-btn" style={{ whiteSpace: 'nowrap' }}>
              Cohort leaderboard
            </Link>
          </div>
        }
      />

      {loading ? (
        <section className="home-stats-grid" aria-label="Loading achievements">
          {[0, 1, 2].map((i) => (
            <div key={i} className="home-stat-card">
              <Skeleton width={100} height={12} />
              <Skeleton width={64} height={32} />
            </div>
          ))}
        </section>
      ) : error ? (
        <ErrorState thing="achievements" onRetry={loadData} />
      ) : badges.length === 0 ? (
        <EmptyState
          title="No badges yet"
          description="Complete a practice session or study streak to unlock milestone badges."
          actionText="Start practice"
          actionTo="/practice"
        />
      ) : (
        <section className="home-stats-grid" aria-label="Achievement summary">
          <StatMetricCard
            id="badges"
            label={isNarrow ? 'Badges' : 'Badges earned'}
            value={badges.length > 0 ? `${totalUnlocked}` : '—'}
            hint={badges.length === 0 ? 'No badges loaded yet' : null}
            tooltip="Total milestone badges unlocked from your verified study activity."
          />
          <StatMetricCard
            id="topics"
            label={isNarrow ? 'Topics' : 'Topics studied'}
            value={`${overview?.topics_studied ?? 0}`}
            tooltip="Distinct syllabus topics studied across your subjects."
          />
          <StatMetricCard
            id="points"
            label="Points"
            value={points.toLocaleString()}
            tooltip="Total points earned from daily tasks, quizzes, and exam practice."
          />
        </section>
      )}

      {!loading && badges.length > 0 && (
        <section className="progress-section" aria-label="Badges">
          <h3 className="progress-section-title">Badges</h3>
          <div className="badges-paper-grid">
            {badges.map((b) => {
              const earnedDate = b.unlocked_at
                ? new Date(b.unlocked_at).toLocaleDateString(undefined, {
                  month: 'short',
                  day: 'numeric',
                })
                : null;
              return (
                <div
                  key={b.id}
                  className={`badge-paper-card ${b.unlocked ? 'is-earned' : 'is-locked'}`}
                >
                  <div className="badge-paper-head">
                    <Icon
                      name={b.unlocked ? getBadgeIconName(b.icon) : 'shield'}
                      size={18}
                      style={{ color: b.unlocked ? 'var(--ink)' : 'var(--muted)' }}
                    />
                    <span className="badge-paper-name">{b.name}</span>
                  </div>
                  <p className="badge-paper-meta">
                    {b.unlocked
                      ? earnedDate
                        ? `Earned ${earnedDate}`
                        : 'Earned'
                      : b.description}
                  </p>
                </div>
              );
            })}
          </div>
        </section>
      )}
    </Page>
  );
}
