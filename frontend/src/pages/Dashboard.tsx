import { useState, useEffect, useMemo, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useApp } from '../store/AppContext';
import { Icon } from '../components/Icons';
import { api, apiCache } from '../services/api';
import { readStoredExamDate } from '../utils/examDateStorage';
import { syllabusCovered, practiceAccuracy, studyStreak } from '../utils/metrics';
import { isDevDemoMode, getDevDemoData } from '../mocks/demoDashboard';
import type {
  ProgressOverview,
  SubjectProgressItem,
  RecentActivityItem,
  AdaptiveRecommendation,
  DailyTask,
  DashboardSummaryResponse,
} from '../types';

function formatSemesterNumber(semester: string): string {
  const match = (semester || '').match(/(\d+)/);
  return match ? `Semester ${match[1]}` : semester || 'Semester 7';
}

function formatModuleTitle(module?: string | null, topic?: string | null): string {
  const cleanTopic = (topic || '').trim();
  const cleanModule = (module || '').trim();
  if (!cleanTopic) return cleanModule || 'Next topic';
  if (!cleanModule) return cleanTopic;
  const modMatch = cleanModule.match(/(\d+)/);
  if (modMatch) {
    return `Module ${modMatch[1]} · ${cleanTopic}`;
  }
  return `${cleanModule} · ${cleanTopic}`;
}

export default function Dashboard() {
  const { user, semester } = useApp();
  const navigate = useNavigate();

  const demoMode = import.meta.env.DEV && isDevDemoMode();
  const demoData = useMemo(() => (import.meta.env.DEV && demoMode ? getDevDemoData() : null), [demoMode]);
  const initialSummary = demoData?.summary ?? apiCache.peek<DashboardSummaryResponse>('dashboard_summary');

  const [loading, setLoading] = useState(!initialSummary);
  const [error, setError] = useState<string | null>(null);
  const [overview, setOverview] = useState<ProgressOverview | null>(initialSummary?.overview || null);
  const [subjects, setSubjects] = useState<SubjectProgressItem[]>(initialSummary?.active_subjects || []);
  const [recentActivity, setRecentActivity] = useState<RecentActivityItem | null>(() => {
    return initialSummary?.recent_activity && initialSummary.recent_activity.length > 0
      ? initialSummary.recent_activity[0]
      : null;
  });
  const [recommendations, setRecommendations] = useState<AdaptiveRecommendation[]>([]);
  const [todayTask, setTodayTask] = useState<DailyTask | null>(initialSummary?.today_task || null);
  const [streakDays, setStreakDays] = useState<number>(
    initialSummary?.current_streak ?? user?.current_streak ?? 0
  );
  const [askQuery, setAskQuery] = useState('');
  const [openTip, setOpenTip] = useState<string | null>(null);
  const [isNarrow, setIsNarrow] = useState<boolean>(() =>
    typeof window !== 'undefined' ? window.innerWidth < 600 : false
  );

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const mq = window.matchMedia('(max-width: 599px)');
    const onChange = (e: MediaQueryListEvent) => setIsNarrow(e.matches);
    setIsNarrow(mq.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  const now = new Date();
  const weekday = now.toLocaleDateString(undefined, { weekday: 'long' });
  const hour = now.getHours();
  const greeting = hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening';
  const firstName = (user?.username || 'Student').trim().split(/[\s._-]+/)[0] || 'Student';

  useEffect(() => {
    const timer = setTimeout(() => {
      import('./Subjects');
    }, 1200);
    return () => clearTimeout(timer);
  }, []);

  useEffect(() => {
    if (demoData) {
      setOverview(demoData.overview);
      setSubjects(demoData.subjects);
      setRecentActivity(demoData.summary.recent_activity[0] || null);
      setTodayTask(null);
      setStreakDays(demoData.summary.current_streak);
      setLoading(false);
      setError(null);
      return;
    }
    loadDashboardData();
  }, [semester, demoData]);

  async function loadDashboardData() {
    if (!apiCache.peek('dashboard_summary')) {
      setLoading(true);
    }
    setError(null);
    try {
      const summary = await api.dashboard.summary();
      setOverview(summary.overview);
      setSubjects(summary.active_subjects || []);
      setTodayTask(summary.today_task || null);
      setStreakDays(summary.current_streak ?? user?.current_streak ?? 0);
      setRecentActivity(
        summary.recent_activity && summary.recent_activity.length > 0
          ? summary.recent_activity[0]
          : null
      );

      if (summary.active_subjects && summary.active_subjects.length > 0) {
        const parts = (semester || 'S7 CSE').split(' ');
        const semFilter = parts[0] || 'S7';
        const branchFilter = parts[1] || 'CSE';
        const cacheKey = `academic_subjects_?branch=${branchFilter}&semester=${semFilter}`;
        if (!apiCache.peek(cacheKey)) {
          apiCache.set(cacheKey, {
            items: summary.active_subjects.map((s) => ({
              id: s.subject_id,
              code: s.subject_code,
              name: s.subject_name,
              branch: branchFilter,
              semester: semFilter,
              document_count: s.document_count ?? 0,
              created_at: new Date().toISOString(),
              updated_at: new Date().toISOString(),
            })),
            total: summary.active_subjects.length,
          });
        }
      }

      api.adaptive
        .recommendations(3)
        .then((recsRes) => {
          if (recsRes?.items) {
            setRecommendations(recsRes.items);
          }
        })
        .catch(() => {
          // Non-blocking fallback
        });
    } catch (err: any) {
      setError(err?.message || "Can't reach the KTU AI server. Check your connection.");
    } finally {
      setLoading(false);
    }
  }

  // Nearest upcoming exam date across current semester subjects (or dev demo fixture)
  const nearestExam = useMemo(() => {
    if (demoData) return demoData.examCountdown;
    if (!subjects.length) return null;
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    let best: { days: number; label: string } | null = null;
    for (const s of subjects) {
      const stored = readStoredExamDate(s.subject_id);
      if (!stored.date) continue;
      const target = new Date(`${stored.date}T00:00:00`);
      if (Number.isNaN(target.getTime())) continue;
      const diffDays = Math.ceil((target.getTime() - today.getTime()) / (1000 * 60 * 60 * 24));
      if (diffDays < 0) continue;
      if (!best || diffDays < best.days) {
        best = {
          days: diffDays,
          label: `${s.subject_code} exam`,
        };
      }
    }
    return best;
  }, [subjects, demoData]);

  // Hero priority: (a) last-studied topic, (b) top recommended adaptive task, (c) first incomplete topic of lowest-progress subject
  const hero = useMemo(() => {
    if (recentActivity && (recentActivity.topic || recentActivity.query)) {
      const topicTitle = recentActivity.topic || recentActivity.query || 'Continue study';
      const matchedSubj = subjects.find((s) => s.subject_code === recentActivity.subject_code);
      const subjLine = [
        recentActivity.subject_code,
        recentActivity.subject_name || matchedSubj?.subject_name,
      ]
        .filter(Boolean)
        .join(' ');
      return {
        eyebrow: 'Pick up where you left off',
        title: formatModuleTitle(recentActivity.module, topicTitle),
        meta: `${subjLine ? `${subjLine} · ` : ''}about 15 min`,
        ctaLabel: 'Resume',
        to: `/assistant?topic=${encodeURIComponent(topicTitle)}`,
      };
    }

    const topRec = recommendations[0];
    if (topRec && topRec.topic) {
      const matchedSubj = subjects.find((s) => s.subject_code === topRec.subject_code);
      const subjLine = [topRec.subject_code, matchedSubj?.subject_name].filter(Boolean).join(' ');
      return {
        eyebrow: 'Pick up where you left off',
        title: formatModuleTitle(null, topRec.topic),
        meta: `${subjLine ? `${subjLine} · ` : ''}about 15 min`,
        ctaLabel: 'Resume',
        to:
          topRec.suggested_activity === 'QUIZ'
            ? '/practice'
            : `/assistant?topic=${encodeURIComponent(topRec.topic)}`,
      };
    }

    if (todayTask && (todayTask.topic || todayTask.title)) {
      const topicTitle = todayTask.topic || todayTask.title;
      return {
        eyebrow: 'Pick up where you left off',
        title: formatModuleTitle(todayTask.module, topicTitle),
        meta: `${[todayTask.subject_code, todayTask.subject_name].filter(Boolean).join(' ')} · about ${todayTask.estimated_minutes || 15} min`,
        ctaLabel: 'Resume',
        to: `/assistant?topic=${encodeURIComponent(topicTitle)}`,
      };
    }

    const incompleteSubjects = subjects
      .filter((s) => {
        if (typeof s.topics_total !== 'number' || s.topics_total <= 0) return false;
        const done = s.topics_covered ?? s.topics_studied ?? 0;
        return done < s.topics_total;
      })
      .sort((a, b) => {
        const aRatio = (a.topics_covered ?? a.topics_studied ?? 0) / (a.topics_total || 1);
        const bRatio = (b.topics_covered ?? b.topics_studied ?? 0) / (b.topics_total || 1);
        return aRatio - bRatio;
      });

    if (incompleteSubjects.length > 0) {
      const s = incompleteSubjects[0];
      return {
        eyebrow: 'Pick up where you left off',
        title: `Module 1 · ${s.subject_name}`,
        meta: `${s.subject_code} ${s.subject_name} · about 15 min`,
        ctaLabel: 'Resume',
        to: `/subjects/${s.subject_id}`,
      };
    }

    return {
      eyebrow: 'Pick up where you left off',
      title: 'Start your first topic',
      meta: 'Choose a subject from your current semester to begin.',
      ctaLabel: 'Browse subjects',
      to: '/subjects',
    };
  }, [recentActivity, recommendations, todayTask, subjects]);

  const coveredPct = useMemo(() => syllabusCovered(subjects), [subjects]);
  const accuracyPct = useMemo(
    () => practiceAccuracy({ overview, subjects }),
    [overview, subjects]
  );
  const streak = useMemo(() => studyStreak(streakDays), [streakDays]);

  function handleAskSubmit(e: FormEvent) {
    e.preventDefault();
    const q = askQuery.trim();
    if (q) {
      navigate(`/assistant?q=${encodeURIComponent(q)}`);
    } else {
      navigate('/assistant');
    }
  }

  const statItems = [
    {
      id: 'syllabus',
      label: isNarrow ? 'Syllabus' : 'Syllabus covered',
      value: coveredPct !== null ? `${coveredPct}%` : '—',
      hint: coveredPct === null ? 'Open a subject to begin' : null,
      tip: 'Share of topics completed across all subjects in your current semester.',
    },
    {
      id: 'accuracy',
      label: isNarrow ? 'Accuracy' : 'Practice accuracy',
      value: accuracyPct !== null ? `${accuracyPct}%` : '—',
      hint: accuracyPct === null ? 'No practice yet' : null,
      tip: 'Percentage of correct answers across your attempted practice questions.',
    },
    {
      id: 'streak',
      label: isNarrow ? 'Streak' : 'Study streak',
      value: streak > 0 ? `${streak} day${streak === 1 ? '' : 's'}` : '—',
      hint: streak === 0 ? 'Study today to start one' : null,
      tip: 'Consecutive days with recorded study, practice, or assistant activity.',
    },
  ];

  return (
    <div className="home-page">
      {/* 1. Header */}
      <header className="home-header">
        <span className="home-eyebrow">
          {weekday} · {formatSemesterNumber(semester)}
        </span>
        <h1>
          {greeting}, {firstName}
        </h1>
      </header>

      {error && (
        <div className="home-error-banner" role="alert">
          <div className="home-error-msg">
            <Icon name="help" size={18} />
            <span>{error}</span>
          </div>
          <button type="button" className="outline-btn" onClick={loadDashboardData}>
            Retry
          </button>
        </div>
      )}

      {/* 2. Hero */}
      {loading ? (
        <section className="home-hero" aria-label="Loading current study topic">
          <div className="home-hero-body" style={{ flex: 1 }}>
            <div className="skeleton-block" style={{ width: 160, height: 12 }} />
            <div className="skeleton-block" style={{ width: '65%', height: 28 }} />
            <div className="skeleton-block" style={{ width: 220, height: 14 }} />
          </div>
          <div className="skeleton-block" style={{ width: 108, height: 40, borderRadius: 999 }} />
        </section>
      ) : (
        <section className="home-hero" aria-label="Pick up where you left off">
          <div className="home-hero-body">
            <span className="home-hero-eyebrow">{hero.eyebrow}</span>
            <h2>{hero.title}</h2>
            <p className="home-hero-meta">{hero.meta}</p>
            {nearestExam && (
              <span className="home-hero-exam-pill">
                {nearestExam.days === 0
                  ? `Exam today · ${nearestExam.label}`
                  : `${nearestExam.days} day${nearestExam.days === 1 ? '' : 's'} to ${nearestExam.label}`}
              </span>
            )}
          </div>
          <Link to={hero.to} className="primary-btn home-hero-cta">
            {hero.ctaLabel}
          </Link>
        </section>
      )}

      {/* 3. Ask Bar */}
      <section className="home-ask-wrap" aria-label="Ask the assistant">
        <form className="home-ask-form" onSubmit={handleAskSubmit}>
          <input
            type="text"
            value={askQuery}
            onChange={(e) => setAskQuery(e.target.value)}
            placeholder={
              isNarrow
                ? 'Ask a question…'
                : 'Ask about a syllabus topic, a PYQ, or a derivation…'
            }
            aria-label="Ask about a syllabus topic, a PYQ, or a derivation"
          />
          <button type="submit" className="home-ask-send" aria-label="Send question">
            <Icon name="send" size={15} />
          </button>
        </form>
        <Link to="/assistant" className="home-ask-link">
          Open full-screen assistant
        </Link>
      </section>

      {/* 4. Stats Row */}
      {loading ? (
        <section className="home-stats-grid" aria-label="Loading study metrics">
          {[0, 1, 2].map((i) => (
            <div key={i} className="home-stat-card">
              <div className="skeleton-block" style={{ width: 110, height: 12 }} />
              <div className="skeleton-block" style={{ width: 72, height: 32 }} />
            </div>
          ))}
        </section>
      ) : (
        <section className="home-stats-grid" aria-label="Study metrics">
          {statItems.map((stat) => {
            const isOpen = openTip === stat.id;
            return (
              <div key={stat.id} className="home-stat-card">
                <div className="home-stat-top">
                  <span className="home-stat-label">{stat.label}</span>
                  <div className={`info-tip-wrap ${isOpen ? 'is-open' : ''}`}>
                    <button
                      type="button"
                      className="info-tip-btn"
                      aria-label={`About ${stat.label}`}
                      aria-expanded={isOpen}
                      onClick={() => setOpenTip(isOpen ? null : stat.id)}
                      onBlur={() => {
                        if (isOpen) setOpenTip(null);
                      }}
                    >
                      <span className="info-tip-circle" aria-hidden="true">i</span>
                    </button>
                    <span className="info-tip-popover" role="tooltip">
                      {stat.tip}
                    </span>
                  </div>
                </div>
                <div className="home-stat-value">{stat.value}</div>
                {stat.hint && <span className="home-stat-hint">{stat.hint}</span>}
              </div>
            );
          })}
        </section>
      )}

      {/* 5. Subjects List */}
      <section className="home-subjects-section" aria-label="Your subjects">
        <div className="home-subjects-head">
          <h3>Your subjects</h3>
          <Link to="/subjects" className="view-all">
            View all
          </Link>
        </div>

        {loading ? (
          <div className="home-subjects-list">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="home-subject-row">
                <div className="home-subject-info">
                  <div className="skeleton-block" style={{ width: 180, height: 15 }} />
                  <div className="skeleton-block" style={{ width: 80, height: 12, marginTop: 4 }} />
                </div>
                <div className="skeleton-block" style={{ width: '100%', height: 6 }} />
                <div className="skeleton-block" style={{ width: 96, height: 14 }} />
              </div>
            ))}
          </div>
        ) : subjects.length > 0 ? (
          <div className="home-subjects-list">
            {subjects.map((s) => {
              const hasTotal = typeof s.topics_total === 'number' && s.topics_total > 0;
              const rawCovered = s.topics_covered ?? s.topics_studied;
              const hasTopicRatio = hasTotal && typeof rawCovered === 'number';
              const completed = hasTopicRatio
                ? Math.min(s.topics_total!, Math.max(0, rawCovered!))
                : null;
              const pct = hasTopicRatio
                ? Math.round((completed! / s.topics_total!) * 100)
                : typeof s.topic_coverage === 'number'
                ? Math.round(s.topic_coverage)
                : null;

              return (
                <Link key={s.subject_id} to={`/subjects/${s.subject_id}`} className="home-subject-row">
                  <div className="home-subject-info">
                    <span className="home-subject-name">{s.subject_name}</span>
                    <span className="home-subject-code">{s.subject_code}</span>
                  </div>
                  {pct !== null ? (
                    <div className="home-subject-bar-track" aria-hidden="true">
                      <div
                        className="home-subject-bar-fill"
                        style={{ '--bar-width': `${pct}%` } as React.CSSProperties}
                      />
                    </div>
                  ) : (
                    <div aria-hidden="true" />
                  )}
                  {hasTopicRatio ? (
                    <span className="home-subject-topics">
                      {completed}/{s.topics_total} topics
                    </span>
                  ) : (
                    <span className="home-subject-topics" aria-hidden="true" />
                  )}
                  <span className="home-subject-pct">{pct !== null ? `${pct}%` : '—'}</span>
                </Link>
              );
            })}
          </div>
        ) : (
          <div className="home-empty-box">
            <p>No subjects are listed for {semester} yet.</p>
            <Link to="/settings" className="outline-btn">
              Change semester
            </Link>
          </div>
        )}
      </section>
    </div>
  );
}
