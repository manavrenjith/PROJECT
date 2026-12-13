import { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import { Icon } from './Icons';
import { api } from '../services/api';
import type { ProgressOverview, DailyTask } from '../types';

interface ProgressCardProps {
  overview?: ProgressOverview | null;
  todayTask?: DailyTask | null;
}

export default function ProgressCard({ overview: propOverview, todayTask: propTask }: ProgressCardProps) {
  const [overview, setOverview] = useState<ProgressOverview | null>(propOverview || null);
  const [todayTask, setTodayTask] = useState<DailyTask | null>(propTask || null);
  const [loading, setLoading] = useState(!propOverview);

  useEffect(() => {
    if (propOverview) {
      setOverview(propOverview);
    }
    if (propTask !== undefined) {
      setTodayTask(propTask);
    }
  }, [propOverview, propTask]);

  useEffect(() => {
    if (propOverview === undefined) {
      loadCardData();
    }
  }, []);

  async function loadCardData() {
    try {
      const [ov, task] = await Promise.allSettled([
        api.progress.overview(),
        api.dailyTasks.getToday(),
      ]);
      if (ov.status === 'fulfilled') setOverview(ov.value);
      if (task.status === 'fulfilled') setTodayTask(task.value);
    } catch {
      // Offline fallback
    } finally {
      setLoading(false);
    }
  }

  const accuracy = overview?.average_quiz_percentage !== null && overview?.average_quiz_percentage !== undefined
    ? Math.round(overview.average_quiz_percentage)
    : 0;

  const topicsCount = overview?.topics_studied ?? 0;
  const tasksCount = overview?.tasks_completed ?? 0;
  const quizzesCount = overview?.quizzes_completed ?? 0;

  // Real progress percentage: authoritative overall mastery or quiz accuracy fallback
  const displayPercent =
    overview?.overall_mastery_percentage !== null && overview?.overall_mastery_percentage !== undefined
      ? Math.round(overview.overall_mastery_percentage)
      : accuracy > 0
      ? accuracy
      : topicsCount > 0
      ? Math.min(100, topicsCount * 10)
      : 0;

  return (
    <aside className="overall-card">
      <div className="section-title">
        <h3 style={{ margin: 0, fontSize: 15, fontWeight: 700 }}>Overall Progress</h3>
        <Link to="/progress" className="view-link">
          Analytics →
        </Link>
      </div>

      <div className="overall-main">
        <div
          className="ring"
          style={{
            background: `conic-gradient(var(--accent) ${displayPercent}%, var(--line) 0)`,
          }}
        >
          <span>{displayPercent}%</span>
        </div>
        <div>
          <h3 style={{ margin: '0 0 4px', fontSize: 15 }}>
            {displayPercent > 0
              ? `${topicsCount} Verified Topic${topicsCount !== 1 ? 's' : ''}`
              : 'Begin Your Learning'}
          </h3>
          <p style={{ margin: 0, color: 'var(--muted)', fontSize: 12, lineHeight: 1.45 }}>
            {displayPercent > 0
              ? `${tasksCount} daily tasks & ${quizzesCount} knowledge checks evaluated.`
              : 'Study syllabus notes and complete practice checks to build your verified score.'}
          </p>
        </div>
      </div>

      <div className="stat-grid">
        <div>
          <Icon name="sparkles" size={17} />
          <b>{topicsCount}</b>
          <small>Topics</small>
        </div>
        <div>
          <Icon name="zap" size={17} />
          <b>{tasksCount}</b>
          <small>Tasks</small>
        </div>
        <div>
          <Icon name="target" size={17} />
          <b>{quizzesCount}</b>
          <small>Quizzes</small>
        </div>
      </div>

      <div className="goal">
        <div>
          <Icon name="zap" size={15} />
          <span style={{ fontWeight: 600, fontSize: 11, textTransform: 'uppercase', letterSpacing: '0.05em' }}>
            Current Focus
          </span>
          <Link to="/practice" style={{ marginLeft: 'auto', fontSize: 11, color: 'var(--accent)' }}>
            Practice
          </Link>
        </div>
        {todayTask ? (
          <>
            <strong>{todayTask.title}</strong>
            <small>
              {todayTask.subject_code ? `${todayTask.subject_code} • ` : ''}
              {todayTask.status === 'COMPLETED' ? 'Completed today' : `Estimated ~${todayTask.estimated_minutes} min`}
            </small>
            <div className="progress-track" style={{ marginTop: 8 }}>
              <div
                className="progress-fill"
                style={{
                  width: todayTask.status === 'COMPLETED' ? '100%' : '35%',
                  background: todayTask.status === 'COMPLETED' ? 'var(--green)' : 'var(--accent)',
                }}
              />
            </div>
          </>
        ) : (
          <>
            <strong>KTU Syllabus Knowledge Check</strong>
            <small>Evaluate your grasp of core engineering topics.</small>
            <div className="progress-track" style={{ marginTop: 8 }}>
              <div className="progress-fill" style={{ width: displayPercent > 0 ? `${displayPercent}%` : '0%' }} />
            </div>
          </>
        )}
      </div>
    </aside>
  );
}
