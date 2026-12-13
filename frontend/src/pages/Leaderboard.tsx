import { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../store/AppContext';
import { Icon } from '../components/Icons';
import PageHeader from '../components/PageHeader';
import LoadingState from '../components/LoadingState';
import { api, apiCache } from '../services/api';
import { isDevDemoMode, getDevDemoLeaderboardData } from '../mocks/demoDashboard';
import type { LeaderboardResponse, LeaderboardEntry } from '../types';

export default function Leaderboard() {
  const { user, semester, setPointHistoryOpen } = useApp();

  // Resolve user's actual profile semester & branch (e.g. "S7", "CSE")
  const profileSem = user?.active_semester || (semester ? semester.split(' ')[0] : 'S7');
  const profileBranch = user?.branch || (semester && semester.split(' ')[1]) || 'CSE';

  const [selectedSemester, setSelectedSemester] = useState<string>(profileSem);
  const [selectedBranch, setSelectedBranch] = useState<string>(profileBranch);

  const demoEnabled = import.meta.env.DEV && isDevDemoMode();
  const demoLeaderboard = demoEnabled ? getDevDemoLeaderboardData() : null;

  const cacheKey = `leaderboard_?semester=${encodeURIComponent(selectedSemester)}&branch=${encodeURIComponent(selectedBranch)}&limit=50`;
  const initialCache = demoLeaderboard || apiCache.peek<LeaderboardResponse>(cacheKey);

  const [data, setData] = useState<LeaderboardResponse | null>(initialCache || null);
  const [loading, setLoading] = useState(!initialCache);

  // Sync when user profile updates or user switches accounts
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
    if (demoEnabled) return;
    loadLeaderboard();
  }, [selectedSemester, selectedBranch, demoEnabled]);

  async function loadLeaderboard() {
    const qKey = `leaderboard_?semester=${encodeURIComponent(selectedSemester)}&branch=${encodeURIComponent(selectedBranch)}&limit=50`;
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
    } catch (err) {
      console.error('Failed to load leaderboard', err);
    } finally {
      setLoading(false);
    }
  }

  const topThree = data?.top_entries.slice(0, 3) || [];
  const remainingEntries = data?.top_entries.slice(3) || [];
  const currentUserEntry = data?.current_user_entry;
  const isUserInTopThree = topThree.some((e) => e.is_current_user);

  return (
    <>
      <PageHeader
        eyebrow="ACADEMIC COHORT STANDING"
        title="Leaderboard & Recognition"
        description="Server-authoritative rankings scoped strictly to your KTU branch and semester cohort. Points are earned via verified learning activities."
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
          <Link to="/practice" className="primary-btn" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <Icon name="target" size={15} />
            <span>Earn ✦ in Practice</span>
          </Link>
        </div>
      </PageHeader>

      {/* Cohort Filter Strip */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: 12,
          marginBottom: 24,
          padding: '12px 18px',
          background: 'var(--panel)',
          borderRadius: 12,
          border: '1px solid var(--line)',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <span style={{ fontSize: 13, color: 'var(--muted)', fontWeight: 600 }}>COHORT:</span>
          <span
            style={{
              padding: '4px 10px',
              borderRadius: 6,
              background: 'var(--accent-subtle)',
              color: 'var(--accent)',
              fontSize: 12,
              fontWeight: 700,
            }}
          >
            KTU {selectedSemester} · {selectedBranch}
          </span>
          <span style={{ fontSize: 12, color: 'var(--muted)' }}>
            ({data?.cohort_size ?? 0} active students enrolled)
          </span>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <label style={{ fontSize: 12, color: 'var(--muted)', display: 'flex', alignItems: 'center', gap: 6 }}>
            Semester:
            <select
              value={selectedSemester}
              onChange={(e) => setSelectedSemester(e.target.value)}
              style={{
                background: 'var(--panel2)',
                color: 'var(--text)',
                border: '1px solid var(--line)',
                borderRadius: 8,
                padding: '4px 8px',
                fontSize: 12,
              }}
            >
              <option value="S1">S1</option>
              <option value="S2">S2</option>
              <option value="S3">S3</option>
              <option value="S4">S4</option>
              <option value="S5">S5</option>
              <option value="S6">S6</option>
              <option value="S7">S7</option>
              <option value="S8">S8</option>
            </select>
          </label>

          <label style={{ fontSize: 12, color: 'var(--muted)', display: 'flex', alignItems: 'center', gap: 6 }}>
            Branch:
            <select
              value={selectedBranch}
              onChange={(e) => setSelectedBranch(e.target.value)}
              style={{
                background: 'var(--panel2)',
                color: 'var(--text)',
                border: '1px solid var(--line)',
                borderRadius: 8,
                padding: '4px 8px',
                fontSize: 12,
              }}
            >
              <option value="CSE">CSE</option>
              <option value="ECE">ECE</option>
              <option value="EEE">EEE</option>
              <option value="ME">ME</option>
              <option value="CE">CE</option>
            </select>
          </label>
        </div>
      </div>

      {loading ? (
        <LoadingState message="Calculating cohort standing..." subtext="Querying authoritative point transactions and accuracy scores" />
      ) : (
        <div style={{ maxWidth: 920, margin: '0 auto' }}>
          {/* Pinned Current User Standing */}
          {currentUserEntry && (
            <div
              style={{
                padding: '18px 24px',
                marginBottom: 24,
                borderRadius: 16,
                border: '1px solid var(--accent)',
                background: 'var(--surface)',
                boxShadow: 'none',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 16 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
                  <div
                    style={{
                      width: 48,
                      height: 48,
                      borderRadius: '50%',
                      background: 'var(--accent)',
                      color: 'var(--on-accent)',
                      display: 'grid',
                      placeItems: 'center',
                      fontSize: 18,
                      fontWeight: 800,
                    }}
                  >
                    #{currentUserEntry.rank}
                  </div>
                  <div>
                    <span style={{ fontSize: 11, color: 'var(--accent)', textTransform: 'uppercase', letterSpacing: '0.06em', fontWeight: 700 }}>
                      YOUR COHORT STANDING
                    </span>
                    <h3 style={{ margin: '2px 0 2px', fontSize: 20 }}>
                      {currentUserEntry.display_name} <span style={{ fontSize: 13, color: 'var(--muted)', fontWeight: 400 }}>(You)</span>
                    </h3>
                    <p style={{ margin: 0, color: 'var(--muted)', fontSize: 12 }}>
                      Ranked #{currentUserEntry.rank} of {data?.cohort_size ?? 1} students in KTU {selectedSemester} {selectedBranch}
                    </p>
                  </div>
                </div>

                <div style={{ display: 'flex', gap: 18, alignItems: 'center' }}>
                  <div style={{ textAlign: 'right' }}>
                    <span style={{ fontSize: 11, color: 'var(--muted)', textTransform: 'uppercase', display: 'block' }}>Accuracy</span>
                    <b style={{ fontSize: 18, color: 'var(--green)' }}>{Math.round(currentUserEntry.accuracy_pct)}%</b>
                  </div>
                  {currentUserEntry.current_streak > 0 && (
                    <div style={{ textAlign: 'right' }}>
                      <span style={{ fontSize: 11, color: 'var(--muted)', textTransform: 'uppercase', display: 'block' }}>Streak</span>
                      <b style={{ fontSize: 18, color: 'var(--warning)', display: 'inline-flex', alignItems: 'center', gap: 3 }}>
                        🔥 {currentUserEntry.current_streak}d
                      </b>
                    </div>
                  )}
                  <div
                    style={{
                      background: 'var(--panel3)',
                      border: '1px solid var(--line)',
                      borderRadius: 12,
                      padding: '8px 16px',
                      textAlign: 'right',
                    }}
                  >
                    <span style={{ fontSize: 10, color: 'var(--muted)', textTransform: 'uppercase', fontWeight: 600, display: 'block' }}>
                      Current Points
                    </span>
                    <b style={{ fontSize: 22, color: 'var(--accent)' }}>
                      ✦ {currentUserEntry.total_points.toLocaleString()}
                    </b>
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Top 3 Podium */}
          {topThree.length > 0 && (
            <div style={{ marginBottom: 32 }}>
              <div style={{ textAlign: 'center', marginBottom: 16 }}>
                <span className="eyebrow" style={{ color: 'var(--accent)', letterSpacing: '0.08em' }}>COHORT TOP PERFORMERS</span>
                <h2 style={{ margin: '4px 0 0', fontSize: 20 }}>Top 3 Podium</h2>
              </div>

              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))',
                  gap: 16,
                  alignItems: 'end',
                }}
              >
                {/* 2nd Place */}
                {topThree[1] && <PodiumCard entry={topThree[1]} medal="🥈" rank={2} color="var(--muted)" height={190} />}

                {/* 1st Place */}
                {topThree[0] && <PodiumCard entry={topThree[0]} medal="🥇" rank={1} color="var(--warning)" height={220} isFirst />}

                {/* 3rd Place */}
                {topThree[2] && <PodiumCard entry={topThree[2]} medal="🥉" rank={3} color="var(--accent)" height={175} />}
              </div>
            </div>
          )}

          {/* Remaining Rankings List (4+) */}
          {remainingEntries.length > 0 ? (
            <div
              style={{
                background: 'var(--panel)',
                borderRadius: 16,
                border: '1px solid var(--line)',
                overflow: 'hidden',
              }}
            >
              <div
                style={{
                  padding: '14px 20px',
                  background: 'var(--panel2)',
                  borderBottom: '1px solid var(--line)',
                  display: 'grid',
                  gridTemplateColumns: '60px 1fr 100px 100px 120px',
                  fontSize: 11,
                  fontWeight: 700,
                  color: 'var(--muted)',
                  textTransform: 'uppercase',
                  letterSpacing: '0.05em',
                }}
              >
                <span>Rank</span>
                <span>Student</span>
                <span style={{ textAlign: 'center' }}>Accuracy</span>
                <span style={{ textAlign: 'center' }}>Streak</span>
                <span style={{ textAlign: 'right' }}>✦ Points</span>
              </div>

              {remainingEntries.map((entry) => (
                <div
                  key={entry.user_id}
                  style={{
                    padding: '14px 20px',
                    borderBottom: '1px solid var(--line)',
                    display: 'grid',
                    gridTemplateColumns: '60px 1fr 100px 100px 120px',
                    alignItems: 'center',
                    background: entry.is_current_user ? 'var(--accent-subtle)' : 'transparent',
                    fontWeight: entry.is_current_user ? 700 : 400,
                  }}
                >
                  <span style={{ fontSize: 14, fontWeight: 700, color: 'var(--muted)' }}>#{entry.rank}</span>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                    <div
                      style={{
                        width: 32,
                        height: 32,
                        borderRadius: '50%',
                        background: 'var(--panel3)',
                        border: '1px solid var(--line)',
                        display: 'grid',
                        placeItems: 'center',
                        fontSize: 12,
                        fontWeight: 700,
                        color: 'var(--text)',
                      }}
                    >
                      {entry.display_name.slice(0, 2).toUpperCase()}
                    </div>
                    <div>
                      <span style={{ fontSize: 14, color: 'var(--text)' }}>{entry.display_name}</span>
                      {entry.is_current_user && (
                        <span
                          style={{
                            marginLeft: 8,
                            padding: '2px 6px',
                            borderRadius: 4,
                            background: 'var(--accent)',
                            color: 'var(--on-accent)',
                            fontSize: 10,
                            fontWeight: 700,
                          }}
                        >
                          YOU
                        </span>
                      )}
                    </div>
                  </div>
                  <span style={{ textAlign: 'center', fontSize: 13, color: 'var(--green)' }}>
                    {entry.accuracy_pct > 0 ? `${Math.round(entry.accuracy_pct)}%` : '—'}
                  </span>
                  <span style={{ textAlign: 'center', fontSize: 13, color: entry.current_streak > 0 ? 'var(--warning)' : 'var(--muted)' }}>
                    {entry.current_streak > 0 ? `🔥 ${entry.current_streak}d` : '—'}
                  </span>
                  <span style={{ textAlign: 'right', fontSize: 15, fontWeight: 700, color: 'var(--accent)' }}>
                    ✦ {entry.total_points.toLocaleString()}
                  </span>
                </div>
              ))}
            </div>
          ) : topThree.length === 0 ? (
            <div
              style={{
                textAlign: 'center',
                padding: '48px 24px',
                background: 'var(--panel)',
                borderRadius: 16,
                border: '1px solid var(--line)',
              }}
            >
              <div style={{ fontSize: 36, marginBottom: 12 }}>🎓</div>
              <h3 style={{ margin: '0 0 6px', fontSize: 17 }}>No Student Activity Yet in {selectedSemester} {selectedBranch}</h3>
              <p style={{ margin: '0 auto 16px', color: 'var(--muted)', fontSize: 13, maxWidth: 440 }}>
                Be the first student in this cohort to practice questions and take the lead on the podium!
              </p>
              <Link to="/practice" className="primary-btn">
                Start Practice Session
              </Link>
            </div>
          ) : null}

          {/* Privacy & Integrity Footer Note */}
          <div
            style={{
              marginTop: 24,
              padding: '14px 18px',
              borderRadius: 12,
              background: 'var(--panel2)',
              border: '1px solid var(--line)',
              display: 'flex',
              alignItems: 'center',
              gap: 12,
              fontSize: 12,
              color: 'var(--muted)',
            }}
          >
            <Icon name="shield" size={16} />
            <span>
              <strong>Academic Integrity & Privacy:</strong> Email addresses and personal identifiers are strictly protected. Rankings are calculated server-side based on verified practice performance, task completions, and streak consistency.
            </span>
          </div>
        </div>
      )}
    </>
  );
}

function PodiumCard({
  entry,
  medal,
  rank,
  color,
  height,
  isFirst = false,
}: {
  entry: LeaderboardEntry;
  medal: string;
  rank: number;
  color: string;
  height: number;
  isFirst?: boolean;
}) {
  return (
    <div
      style={{
        background: isFirst
          ? 'var(--surface)'
          : 'var(--panel)',
        borderRadius: 18,
        border: `2px solid ${isFirst ? color : 'var(--line)'}`,
        padding: '20px 16px',
        textAlign: 'center',
        position: 'relative',
        minHeight: height,
        display: 'flex',
        flexDirection: 'column',
        justifyContent: 'space-between',
        boxShadow: isFirst ? 'none' : 'none',
      }}
    >
      <div>
        <div style={{ fontSize: 32, marginBottom: 4 }}>{medal}</div>
        <span
          style={{
            display: 'inline-block',
            padding: '2px 8px',
            borderRadius: 10,
            background: `${color}20`,
            color: color,
            fontSize: 11,
            fontWeight: 800,
            textTransform: 'uppercase',
            letterSpacing: '0.05em',
            marginBottom: 8,
          }}
        >
          Rank #{rank}
        </span>
        <h4 style={{ margin: '0 0 4px', fontSize: 16, wordBreak: 'break-word' }}>
          {entry.display_name}
          {entry.is_current_user && (
            <span style={{ fontSize: 11, color: 'var(--accent)', display: 'block', fontWeight: 600 }}>
              (You)
            </span>
          )}
        </h4>
        <div style={{ display: 'flex', justifyContent: 'center', gap: 10, fontSize: 11, color: 'var(--muted)' }}>
          <span>{entry.accuracy_pct > 0 ? `${Math.round(entry.accuracy_pct)}% acc` : 'New'}</span>
          {entry.current_streak > 0 && <span>🔥 {entry.current_streak}d</span>}
        </div>
      </div>

      <div
        style={{
          marginTop: 14,
          paddingTop: 12,
          borderTop: '1px solid var(--line)',
        }}
      >
        <span style={{ fontSize: 10, color: 'var(--muted)', textTransform: 'uppercase', display: 'block', fontWeight: 600 }}>
          Points
        </span>
        <b style={{ fontSize: isFirst ? 24 : 20, color: isFirst ? color : 'var(--accent)' }}>
          ✦ {entry.total_points.toLocaleString()}
        </b>
      </div>
    </div>
  );
}
