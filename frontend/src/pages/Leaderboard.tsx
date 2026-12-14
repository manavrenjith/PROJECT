import { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../store/AppContext';
import Page from '../components/Page';
import PageHeader from '../components/PageHeader';
import StatMetricCard from '../components/StatMetricCard';
import Chip from '../components/Chip';
import ErrorState from '../components/ErrorState';
import EmptyState from '../components/EmptyState';
import Skeleton from '../components/Skeleton';
import { api, apiCache } from '../services/api';
import {
  isDevDemoMode,
  getDevDemoLeaderboardData,
  isDevDemoEmptyState,
  isDevDemoLoadingState,
  isDevDemoErrorState,
} from '../mocks/demoDashboard';
import type { LeaderboardResponse, LeaderboardEntry } from '../types';

function getInitials(name: string): string {
  const parts = (name || 'ST').trim().split(/\s+/);
  if (parts.length >= 2) {
    return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
  }
  return (name || 'ST').slice(0, 2).toUpperCase();
}

export default function Leaderboard() {
  const { user, semester, points, setPointHistoryOpen } = useApp();

  const profileSem = user?.active_semester || (semester ? semester.split(' ')[0] : 'S7');
  const profileBranch = user?.branch || (semester && semester.split(' ')[1]) || 'CSE';

  const [selectedSemester, setSelectedSemester] = useState<string>(profileSem);
  const [selectedBranch, setSelectedBranch] = useState<string>(profileBranch);

  const demoEnabled = import.meta.env.DEV && isDevDemoMode();
  const demoLoading = import.meta.env.DEV && isDevDemoLoadingState();
  const demoError = import.meta.env.DEV && isDevDemoErrorState();
  const demoEmpty = import.meta.env.DEV && isDevDemoEmptyState();
  const demoLeaderboard = demoEnabled && !demoEmpty && !demoLoading && !demoError ? getDevDemoLeaderboardData() : null;

  const cacheKey = `leaderboard_?semester=${encodeURIComponent(selectedSemester)}&branch=${encodeURIComponent(selectedBranch)}&limit=50`;
  const initialCache = demoLeaderboard || apiCache.peek<LeaderboardResponse>(cacheKey);

  const [data, setData] = useState<LeaderboardResponse | null>(
    demoLoading || demoError || demoEmpty ? null : initialCache || null
  );
  const [loading, setLoading] = useState(demoLoading || (!demoError && !demoEmpty && !initialCache));
  const [error, setError] = useState<string | null>(
    demoError ? "Couldn't load leaderboard." : null
  );

  useEffect(() => {
    if (user?.active_semester) {
      setSelectedSemester(user.active_semester);
    } else if (semester) {
      const parsed = semester.split(' ')[0];
      if (/^S[1-8]$/i.test(parsed)) {
        setSelectedSemester(parsed.toUpperCase());
      }
    }
  }, [user?.active_semester, semester]);

  useEffect(() => {
    if (user?.branch) {
      setSelectedBranch(user.branch);
    }
  }, [user?.branch]);

  useEffect(() => {
    if (demoEnabled || demoLoading || demoError || demoEmpty) return;
    loadLeaderboard();
  }, [selectedSemester, selectedBranch, points, demoEnabled, demoLoading, demoError, demoEmpty]);

  async function loadLeaderboard() {
    const qKey = `leaderboard_?semester=${encodeURIComponent(selectedSemester)}&branch=${encodeURIComponent(selectedBranch)}&limit=50`;
    setError(null);
    if (!apiCache.peek(qKey)) {
      setLoading(true);
    }
    try {
      const res = await api.leaderboard({
        semester: selectedSemester,
        branch: selectedBranch,
        limit: 50,
      });
      setData(res);
    } catch {
      setError("Couldn't load leaderboard.");
    } finally {
      setLoading(false);
    }
  }

  const topTen = (data?.top_entries || []).slice(0, 10);
  const currentUserEntry = data?.current_user_entry || null;
  const isUserInTopTen = Boolean(
    currentUserEntry && topTen.some((e) => e.is_current_user || e.user_id === currentUserEntry.user_id)
  );

  const renderRow = (entry: LeaderboardEntry) => {
    const displayName = entry.is_current_user
      ? user?.username || entry.display_name
      : entry.display_name;
    return (
      <tr key={entry.user_id} className={entry.is_current_user ? 'is-current' : undefined}>
        <td className="lb-col-rank">
          <span className="lb-rank-num">{entry.rank}</span>
        </td>
        <td className="lb-col-student">
          <div className="lb-student-cell">
            <span className="lb-avatar" aria-hidden="true">
              {getInitials(displayName)}
            </span>
            <span className="lb-student-name">{displayName}</span>
            {entry.is_current_user && <Chip>You</Chip>}
          </div>
        </td>
        <td className="lb-col-accuracy">{Math.round(entry.accuracy_pct)}%</td>
        <td className="lb-col-streak">
          {entry.current_streak} {entry.current_streak === 1 ? 'day' : 'days'}
        </td>
        <td className="lb-col-points">{entry.total_points.toLocaleString()}</td>
      </tr>
    );
  };

  return (
    <Page>
      <PageHeader
        title="Leaderboard"
        description={
          data
            ? `KTU ${selectedSemester} · ${selectedBranch} · ${data.cohort_size} students`
            : `KTU ${selectedSemester} · ${selectedBranch}`
        }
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
            <Link
              to="/practice"
              className="outline-btn"
              style={{ whiteSpace: 'nowrap' }}
            >
              Practice to earn points
            </Link>
          </div>
        }
      />

      <div className="home-stats-grid" style={{ marginBottom: 24 }}>
        <StatMetricCard
          id="lb-rank"
          label="Your rank"
          value={currentUserEntry ? `#${currentUserEntry.rank}` : '—'}
          hint={currentUserEntry ? `of ${data?.cohort_size ?? 1}` : null}
          tooltip="Your current position in your semester and branch cohort."
        />
        <StatMetricCard
          id="lb-points"
          label="Points"
          value={currentUserEntry ? currentUserEntry.total_points.toLocaleString() : '—'}
          tooltip="Total verified points earned from practice and daily study."
        />
        <StatMetricCard
          id="lb-accuracy"
          label="Accuracy"
          value={currentUserEntry ? `${Math.round(currentUserEntry.accuracy_pct)}%` : '—'}
          tooltip="Percentage of correctly answered practice questions."
        />
      </div>

      {loading ? (
        <div className="lb-table-card" aria-busy="true">
          {[1, 2, 3, 4, 5].map((n) => (
            <div key={n} className="lb-skeleton-row">
              <Skeleton width="100%" height={18} />
            </div>
          ))}
        </div>
      ) : error ? (
        <ErrorState thing="leaderboard" onRetry={loadLeaderboard} />
      ) : topTen.length === 0 ? (
        <EmptyState
          icon="progress"
          title="No rankings yet"
          description="Complete a practice session to appear on your cohort leaderboard."
          actionText="Start practice"
          actionTo="/practice"
        />
      ) : (
        <div className="lb-table-card">
          <table className="lb-table">
            <caption className="sr-only">
              Cohort leaderboard rankings for KTU {selectedSemester} {selectedBranch}
            </caption>
            <thead>
              <tr>
                <th scope="col" className="lb-col-rank">Rank</th>
                <th scope="col" className="lb-col-student">Student</th>
                <th scope="col" className="lb-col-accuracy">Accuracy</th>
                <th scope="col" className="lb-col-streak">Streak</th>
                <th scope="col" className="lb-col-points">Points</th>
              </tr>
            </thead>
            <tbody>
              {topTen.map(renderRow)}
              {!isUserInTopTen && currentUserEntry && (() => {
                const lastTopRank = topTen[topTen.length - 1]?.rank;
                const gap =
                  typeof lastTopRank === 'number' && typeof currentUserEntry.rank === 'number'
                    ? Math.max(0, currentUserEntry.rank - lastTopRank - 1)
                    : null;
                return (
                  <>
                    <tr className="lb-sep-row">
                      <td colSpan={5}>
                        {gap && gap > 0 ? `${gap} ${gap === 1 ? 'student' : 'students'} not shown` : ''}
                      </td>
                    </tr>
                    {renderRow(currentUserEntry)}
                  </>
                );
              })()}
            </tbody>
          </table>
        </div>
      )}

      <p className="lb-footer-note">
        Rankings use verified practice activity. Emails are never shown.
      </p>
    </Page>
  );
}
