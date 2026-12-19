import { useState, useEffect, useMemo, type CSSProperties } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../store/AppContext';
import { Icon } from '../components/Icons';
import StatMetricCard from '../components/StatMetricCard';
import SubjectProgressRow from '../components/SubjectProgressRow';
import ErrorState from '../components/ErrorState';
import { api, apiCache } from '../services/api';
import { readStoredExamDate, writeStoredExamDate } from '../utils/examDateStorage';
import { syllabusCovered, practiceAccuracy, studyStreak } from '../utils/metrics';
import {
  isDevDemoMode,
  getDevDemoData,
  isDevDemoEmptyState,
  isDevDemoLoadingState,
  isDevDemoErrorState,
  type DailyActivityPoint,
} from '../mocks/demoDashboard';
import type {
  ProgressOverview,
  SubjectProgressItem,
  WeakTopicItem,
  DashboardSummaryResponse,
} from '../types';

function formatSemesterNumber(semester: string): string {
  const match = (semester || '').match(/(\d+)/);
  return match ? `Semester ${match[1]}` : semester || 'Semester 7';
}

type FocusItem = {
  id: string;
  topic: string;
  subjectCode: string;
  mastery: number | null;
  to: string;
};

export default function Progress() {
  const { user, semester } = useApp();
  const demoEmpty = import.meta.env.DEV && isDevDemoEmptyState();
  const demoLoading = import.meta.env.DEV && isDevDemoLoadingState();
  const demoError = import.meta.env.DEV && isDevDemoErrorState();
  const demoData = useMemo(
    () => (import.meta.env.DEV && isDevDemoMode() ? getDevDemoData() : null),
    []
  );

  const cachedOverview = demoEmpty
    ? null
    : (demoData?.overview ?? apiCache.peek<ProgressOverview>('progress_overview'));
  const cachedSubjects = demoEmpty
    ? { items: [], total: 0 }
    : demoData
      ? { items: demoData.subjects, total: demoData.subjects.length }
      : apiCache.peek<{ items: SubjectProgressItem[]; total: number }>('progress_subjects');
  const cachedSummary = demoEmpty
    ? null
    : (demoData?.summary ?? apiCache.peek<DashboardSummaryResponse>('dashboard_summary'));

  const [loading, setLoading] = useState(demoLoading || (!demoError && !cachedOverview && !cachedSubjects));
  const [error, setError] = useState<string | null>(
    demoError ? "Couldn't load your progress." : null
  );
  const [overview, setOverview] = useState<ProgressOverview | null>(cachedOverview || null);
  const [subjects, setSubjects] = useState<SubjectProgressItem[]>(cachedSubjects?.items || []);
  const [weakTopics, setWeakTopics] = useState<WeakTopicItem[]>([]);
  const [dailyActivity, setDailyActivity] = useState<DailyActivityPoint[]>(
    demoData?.dailyActivity || []
  );
  const [examDates, setExamDates] = useState<Record<string, string>>({});
  const [pickerOpen, setPickerOpen] = useState(false);
  const [pickerSubjectId, setPickerSubjectId] = useState('');
  const [pickerDate, setPickerDate] = useState('');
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

  useEffect(() => {
    if (demoLoading) {
      setLoading(true);
      setError(null);
      return;
    }
    if (demoError) {
      setLoading(false);
      setError("Couldn't load your progress.");
      return;
    }
    if (demoEmpty) {
      setOverview(null);
      setSubjects([]);
      setDailyActivity([]);
      setExamDates({});
      setLoading(false);
      setError(null);
      return;
    }
    if (demoData) {
      setOverview(demoData.overview);
      setSubjects(demoData.subjects);
      setDailyActivity(demoData.dailyActivity);
      const mergedDates: Record<string, string> = { ...demoData.examDatesBySubjectId };
      for (const s of demoData.subjects) {
        const res = readStoredExamDate(s.subject_id);
        if (res.date) mergedDates[s.subject_id] = res.date;
      }
      setExamDates(mergedDates);
      setLoading(false);
      setError(null);
      return;
    }
    loadProgress();
  }, [demoData, demoLoading, demoError]);

  useEffect(() => {
    if (demoData || subjects.length === 0) return;
    const nextMap: Record<string, string> = {};
    for (const s of subjects) {
      const res = readStoredExamDate(s.subject_id);
      if (res.date) nextMap[s.subject_id] = res.date;
    }
    setExamDates(nextMap);
  }, [subjects, demoData]);

  async function loadProgress() {
    if (!apiCache.peek('progress_overview') && !apiCache.peek('progress_subjects')) {
      setLoading(true);
    }
    setError(null);
    try {
      const [ovRes, subRes, wtRes] = await Promise.allSettled([
        api.progress.overview(),
        api.progress.subjects(),
        api.progress.weakTopics(),
      ]);

      if (ovRes.status === 'fulfilled') setOverview(ovRes.value);
      if (subRes.status === 'fulfilled') setSubjects(subRes.value.items || []);
      if (wtRes.status === 'fulfilled') setWeakTopics(wtRes.value.items || []);
      if (ovRes.status === 'rejected' && subRes.status === 'rejected') {
        setError("Can't reach the KTU AI server. Check your connection.");
      }
    } catch (err: any) {
      setError(err?.message || "Can't reach the KTU AI server. Check your connection.");
    } finally {
      setLoading(false);
    }
  }

  const coveredPct = useMemo(() => syllabusCovered(subjects), [subjects]);
  const accuracyPct = useMemo(
    () => practiceAccuracy({ overview, subjects }),
    [overview, subjects]
  );
  const streak = useMemo(
    () =>
      demoEmpty
        ? 0
        : studyStreak(cachedSummary?.current_streak ?? user?.current_streak ?? 0),
    [demoEmpty, cachedSummary?.current_streak, user?.current_streak]
  );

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

  // Goals computed from examDates + subjects
  const goalRows = useMemo(() => {
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    return subjects
      .filter((s) => Boolean(examDates[s.subject_id]))
      .map((s) => {
        const iso = examDates[s.subject_id];
        const target = new Date(`${iso}T00:00:00`);
        const daysLeft = Math.max(
          0,
          Math.ceil((target.getTime() - today.getTime()) / (1000 * 60 * 60 * 24))
        );
        const weeksLeft = Math.max(1, daysLeft / 7);
        const hasTotal = typeof s.topics_total === 'number' && s.topics_total > 0;
        const done = s.topics_covered ?? s.topics_studied ?? 0;
        const remaining = hasTotal ? Math.max(0, s.topics_total! - done) : null;
        const pace =
          remaining !== null && remaining > 0 ? Math.ceil(remaining / weeksLeft) : null;
        const dateLabel = target.toLocaleDateString(undefined, {
          month: 'short',
          day: 'numeric',
        });
        return {
          id: s.subject_id,
          name: s.subject_name,
          code: s.subject_code,
          daysLeft,
          dateLabel,
          pace,
        };
      })
      .sort((a, b) => a.daysLeft - b.daysLeft);
  }, [subjects, examDates]);

  const subjectsWithoutDate = useMemo(
    () => subjects.filter((s) => !examDates[s.subject_id]),
    [subjects, examDates]
  );

  function openExamPicker() {
    const first = subjectsWithoutDate[0] || subjects[0];
    if (first && !pickerSubjectId) setPickerSubjectId(first.subject_id);
    setPickerOpen(true);
  }

  function handleSaveExamDate(e: React.FormEvent) {
    e.preventDefault();
    const sid = pickerSubjectId || subjectsWithoutDate[0]?.subject_id || subjects[0]?.subject_id;
    if (!sid || !pickerDate) return;
    writeStoredExamDate(sid, pickerDate);
    setExamDates((prev) => ({ ...prev, [sid]: pickerDate }));
    setPickerOpen(false);
    setPickerDate('');
  }

  // Weak topics (up to 5, sorted by lowest mastery)
  const focusItems: FocusItem[] = useMemo(() => {
    if (demoData) {
      return [...demoData.weakTopics]
        .sort((a, b) => a.mastery - b.mastery)
        .slice(0, 5)
        .map((w) => ({
          id: w.id,
          topic: w.topic,
          subjectCode: w.subject_code,
          mastery: w.mastery,
          to: w.to,
        }));
    }
    return [...weakTopics]
      .sort((a, b) => (a.quiz_average_percentage ?? 100) - (b.quiz_average_percentage ?? 100))
      .slice(0, 5)
      .map((w, idx) => ({
        id: `${w.topic}-${idx}`,
        topic: w.topic,
        subjectCode: w.subject_code || 'KTU',
        mastery:
          w.quiz_average_percentage !== null && w.quiz_average_percentage !== undefined
            ? Math.round(w.quiz_average_percentage)
            : null,
        to: `/practice?topic=${encodeURIComponent(w.topic)}`,
      }));
  }, [demoData, weakTopics]);

  const maxWeeklyCount = useMemo(
    () => Math.max(1, ...dailyActivity.map((d) => d.count)),
    [dailyActivity]
  );

  const practiceCounts = useMemo(() => {
    if (!overview) return [];
    const items: Array<{ key: string; label: string; value: number }> = [];
    if (typeof overview.quizzes_completed === 'number') {
      items.push({ key: 'quizzes', label: 'Quizzes', value: overview.quizzes_completed });
    }
    if (typeof overview.exam_practices_completed === 'number') {
      items.push({
        key: 'exams',
        label: 'Exam practices',
        value: overview.exam_practices_completed,
      });
    }
    if (typeof overview.pyqs_completed === 'number') {
      items.push({ key: 'pyqs', label: 'PYQs', value: overview.pyqs_completed });
    }
    if (typeof overview.tasks_completed === 'number') {
      items.push({ key: 'tasks', label: 'Tasks', value: overview.tasks_completed });
    }
    return items;
  }, [overview]);

  return (
    <div className="home-page">
      {/* 1. Header */}
      <header className="home-header">
        <span className="home-eyebrow">Progress · {formatSemesterNumber(semester)}</span>
        <h1>Your progress</h1>
      </header>

      {error ? (
        <ErrorState thing="your progress" onRetry={loadProgress} />
      ) : (
        <>

      {/* 2. Stats Row */}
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
          {statItems.map((stat) => (
            <StatMetricCard
              key={stat.id}
              id={stat.id}
              label={stat.label}
              value={stat.value}
              hint={stat.hint}
              tooltip={stat.tip}
            />
          ))}
        </section>
      )}

      {/* 3. Goals */}
      <section className="progress-section" aria-label="Goals">
        <h3 className="progress-section-title">Goals</h3>
        {loading ? (
          <div className="progress-card-list">
            <div className="progress-list-row">
              <div className="skeleton-block" style={{ width: '55%', height: 16 }} />
              <div className="skeleton-block" style={{ width: 90, height: 16 }} />
            </div>
          </div>
        ) : goalRows.length > 0 ? (
          <div className="progress-card-list">
            {goalRows.map((g) => (
              <div key={g.id} className="progress-list-row goal-row">
                <div className="goal-row-main">
                  <span className="goal-row-title">{g.name}</span>
                  <span className="goal-row-sub">
                    {g.code}
                    {g.pace !== null ? ` · About ${g.pace} topics a week to finish` : ''}
                  </span>
                </div>
                <div className="goal-row-right">
                  <span className="goal-days-left">
                    {g.daysLeft === 0 ? 'Today' : `${g.daysLeft} day${g.daysLeft === 1 ? '' : 's'} left`}
                  </span>
                  <span className="goal-date-label">{g.dateLabel}</span>
                </div>
              </div>
            ))}
            {subjectsWithoutDate.length > 0 ? (
              <div className="progress-list-row goal-quiet-row" data-testid="progress-exam-date-note">
                <span className="goal-quiet-text">
                  {subjectsWithoutDate.length} subject{subjectsWithoutDate.length === 1 ? '' : 's'} without an exam date · Saved on this device only.
                </span>
                <button type="button" className="outline-btn" onClick={openExamPicker}>
                  Set an exam date
                </button>
              </div>
            ) : (
              <div className="progress-list-row goal-quiet-row" data-testid="progress-exam-date-note">
                <span className="goal-quiet-text">Saved on this device only.</span>
              </div>
            )}
          </div>
        ) : (
          <div className="home-empty-box">
            <p>Add an exam date to see how many topics a week you need. Saved on this device only.</p>
            {subjects.length > 0 && (
              <button type="button" className="outline-btn" onClick={openExamPicker}>
                Set an exam date
              </button>
            )}
          </div>
        )}

        {pickerOpen && subjects.length > 0 && (
          <form className="goal-picker-form" onSubmit={handleSaveExamDate}>
            <select
              aria-label="Select subject"
              value={pickerSubjectId || subjectsWithoutDate[0]?.subject_id || subjects[0]?.subject_id}
              onChange={(e) => setPickerSubjectId(e.target.value)}
            >
              {(subjectsWithoutDate.length > 0 ? subjectsWithoutDate : subjects).map((s) => (
                <option key={s.subject_id} value={s.subject_id}>
                  {s.subject_code} · {s.subject_name}
                </option>
              ))}
            </select>
            <input
              type="date"
              aria-label="Exam date"
              value={pickerDate}
              onChange={(e) => setPickerDate(e.target.value)}
              required
            />
            <button type="submit" className="primary-btn">
              Save
            </button>
            <button
              type="button"
              className="subtle-btn"
              onClick={() => setPickerOpen(false)}
            >
              Cancel
            </button>
          </form>
        )}
      </section>

      {/* 4. Where to focus */}
      <section className="progress-section" aria-label="Where to focus">
        <h3 className="progress-section-title">Where to focus</h3>
        {loading ? (
          <div className="progress-card-list">
            {[0, 1].map((i) => (
              <div key={i} className="progress-list-row">
                <div className="skeleton-block" style={{ width: '50%', height: 16 }} />
                <div className="skeleton-block" style={{ width: 88, height: 34, borderRadius: 999 }} />
              </div>
            ))}
          </div>
        ) : focusItems.length > 0 ? (
          <div className="progress-card-list">
            {focusItems.map((item) => (
              <div key={item.id} className="progress-list-row focus-row">
                <div className="focus-row-info">
                  <span className="focus-row-title">{item.topic}</span>
                  <span className="focus-row-code">{item.subjectCode}</span>
                </div>
                {item.mastery !== null ? (
                  <div className="focus-row-mastery">
                    <div className="home-subject-bar-track" aria-hidden="true">
                      <div
                        className="home-subject-bar-fill"
                        style={{ '--bar-width': `${item.mastery}%` } as CSSProperties}
                      />
                    </div>
                    <span className="focus-row-pct">{item.mastery}%</span>
                  </div>
                ) : (
                  <div aria-hidden="true" />
                )}
                <Link to={item.to} className="outline-btn focus-practice-btn">
                  Practice
                </Link>
              </div>
            ))}
          </div>
        ) : (
          <div className="home-empty-box">
            <p>Nothing flagged yet. Practice a few questions and weak topics will show up here.</p>
          </div>
        )}
      </section>

      {/* 5. This week (skeleton while loading, hidden if no daily activity data) */}
      {loading ? (
        <section className="progress-section" aria-label="This week">
          <h3 className="progress-section-title">This week</h3>
          <div className="weekly-chart-card" aria-busy="true">
            <div className="weekly-chart" style={{ alignItems: 'flex-end', gap: 12 }}>
              {[42, 64, 28, 76, 52, 88, 60].map((h, idx) => (
                <div key={idx} className="weekly-bar-col">
                  <div className="skeleton-block" style={{ width: '100%', height: h, borderRadius: 6 }} />
                  <div className="skeleton-block" style={{ width: 14, height: 12, marginTop: 6 }} />
                </div>
              ))}
            </div>
          </div>
        </section>
      ) : dailyActivity.length > 0 && (
        <section className="progress-section" aria-label="This week">
          <h3 className="progress-section-title">This week</h3>
          <div className="weekly-chart-card">
            <div className="weekly-chart" aria-hidden="true">
              {dailyActivity.map((day, idx) => {
                const heightPct = day.count > 0 ? Math.max(8, Math.round((day.count / maxWeeklyCount) * 82)) : 0;
                return (
                  <div key={idx} className="weekly-bar-col">
                    <div className="weekly-bar-track">
                      <span className={`weekly-bar-val ${day.isToday ? 'is-today' : ''}`}>
                        {day.count}
                      </span>
                      <div
                        className={`weekly-bar-fill ${day.isToday ? 'is-today' : ''} ${day.count === 0 ? 'is-zero' : ''}`}
                        style={{ height: day.count === 0 ? '2px' : `${heightPct}%` }}
                      />
                    </div>
                    <span className="weekly-bar-day">{day.label}</span>
                  </div>
                );
              })}
            </div>
            <table className="sr-only">
              <caption>Daily study activity for the last 7 days</caption>
              <thead>
                <tr>
                  <th>Day</th>
                  <th>Activities</th>
                </tr>
              </thead>
              <tbody>
                {dailyActivity.map((day, idx) => (
                  <tr key={idx}>
                    <td>{day.isToday ? `${day.dayName} (Today)` : day.dayName}</td>
                    <td>{day.count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* 6. Practice so far */}
      {loading ? (
        <section className="progress-section" aria-label="Practice so far">
          <h3 className="progress-section-title">Practice so far</h3>
          <div className="practice-totals-strip" aria-busy="true">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="practice-total-cell">
                <div className="skeleton-block" style={{ width: 40, height: 26 }} />
                <div className="skeleton-block" style={{ width: 72, height: 12, marginTop: 6 }} />
              </div>
            ))}
          </div>
        </section>
      ) : practiceCounts.length > 0 && (
        <section className="progress-section" aria-label="Practice so far">
          <h3 className="progress-section-title">Practice so far</h3>
          <div className="practice-totals-strip">
            {practiceCounts.map((item) => (
              <div key={item.key} className="practice-total-cell">
                <span className="practice-total-num">{item.value}</span>
                <span className="practice-total-label">{item.label}</span>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* 7. Subjects */}
      <section className="home-subjects-section" aria-label="Subjects">
        <div className="home-subjects-head">
          <h3>Subjects</h3>
        </div>
        {loading ? (
          <div className="home-subjects-list">
            {[0, 1, 2].map((i) => (
              <div key={i} className="home-subject-row">
                <div className="home-subject-info">
                  <div className="skeleton-block" style={{ width: 180, height: 15 }} />
                  <div className="skeleton-block" style={{ width: 80, height: 12, marginTop: 4 }} />
                </div>
                <div className="skeleton-block" style={{ width: '100%', height: 6 }} />
                <div className="skeleton-block" style={{ width: 64, height: 14 }} />
                <div className="skeleton-block" style={{ width: 36, height: 14 }} />
              </div>
            ))}
          </div>
        ) : subjects.length > 0 ? (
          <div className="home-subjects-list">
            {subjects.map((s) => (
              <SubjectProgressRow key={s.subject_id} subject={s} />
            ))}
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
        </>
      )}
    </div>
  );
}
