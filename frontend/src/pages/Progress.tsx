import { useState, useEffect, useMemo } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../store/AppContext';
import { Icon } from '../components/Icons';
import { api, apiCache } from '../services/api';
import { syllabusCovered, practiceAccuracy, studyStreak } from '../utils/metrics';
import { isDevDemoMode, getDevDemoData } from '../mocks/demoDashboard';
import type {
  ProgressOverview,
  SubjectProgressItem,
  WeakTopicItem,
  RecentActivityItem,
  AdaptiveNextResponse,
  AdaptiveRecommendation,
  AdaptiveStudyPlan,
  DashboardSummaryResponse,
} from '../types';

export default function Progress() {
  const { user } = useApp();
  const demoData = useMemo(
    () => (import.meta.env.DEV && isDevDemoMode() ? getDevDemoData() : null),
    []
  );
  const cachedOverview = demoData?.overview ?? apiCache.peek<ProgressOverview>('progress_overview');
  const cachedSubjects = demoData
    ? { items: demoData.subjects, total: demoData.subjects.length }
    : apiCache.peek<{ items: SubjectProgressItem[]; total: number }>('progress_subjects');
  const cachedSummary = demoData?.summary ?? apiCache.peek<DashboardSummaryResponse>('dashboard_summary');

  const [loading, setLoading] = useState(!cachedOverview && !cachedSubjects);
  const [secondaryLoading, setSecondaryLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [overview, setOverview] = useState<ProgressOverview | null>(cachedOverview || null);
  const [subjects, setSubjects] = useState<SubjectProgressItem[]>(cachedSubjects?.items || []);
  const [weakTopics, setWeakTopics] = useState<WeakTopicItem[]>([]);
  const [recentActivities, setRecentActivities] = useState<RecentActivityItem[]>([]);
  const [nextAction, setNextAction] = useState<AdaptiveNextResponse | null>(null);
  const [recommendations, setRecommendations] = useState<AdaptiveRecommendation[]>([]);
  const [studyPlan, setStudyPlan] = useState<AdaptiveStudyPlan | null>(null);

  useEffect(() => {
    if (demoData) {
      setOverview(demoData.overview);
      setSubjects(demoData.subjects);
      setRecentActivities(demoData.summary.recent_activity);
      setLoading(false);
      setSecondaryLoading(false);
      return;
    }
    loadProgress();
  }, [demoData]);

  async function loadProgress() {
    if (!apiCache.peek('progress_overview') && !apiCache.peek('progress_subjects')) {
      setLoading(true);
    }
    setSecondaryLoading(true);
    setError(null);

    // 1. Fetch primary progress essentials immediately so UI renders without delay
    try {
      const [ovRes, subRes, recRes] = await Promise.allSettled([
        api.progress.overview(),
        api.progress.subjects(),
        api.progress.recent(8, 0),
      ]);

      if (ovRes.status === 'fulfilled') {
        setOverview(ovRes.value);
      }
      if (subRes.status === 'fulfilled') {
        setSubjects(subRes.value.items || []);
      }
      if (recRes.status === 'fulfilled') {
        setRecentActivities(recRes.value.items || []);
      }
    } catch (err: any) {
      setError(err?.message || 'Failed to load progress analytics.');
    } finally {
      // Unblock primary page view immediately
      setLoading(false);
    }

    // 2. Load secondary learning intelligence non-blockingly in the background
    Promise.allSettled([
      api.progress.weakTopics(),
      api.adaptive.next(),
      api.adaptive.recommendations(3),
      api.adaptive.studyPlan(7),
    ]).then(([wtRes, nextRes, recsRes, planRes]) => {
      if (wtRes.status === 'fulfilled') {
        setWeakTopics(wtRes.value.items || []);
      }
      if (nextRes.status === 'fulfilled') {
        setNextAction(nextRes.value);
      }
      if (recsRes.status === 'fulfilled') {
        setRecommendations(recsRes.value.items || []);
      }
      if (planRes.status === 'fulfilled') {
        setStudyPlan(planRes.value);
      }
      setSecondaryLoading(false);
    }).catch(() => {
      setSecondaryLoading(false);
    });
  }

  function getActivityIcon(type: string) {
    if (type.includes('QUIZ')) return 'target';
    if (type.includes('TASK')) return 'zap';
    if (type.includes('CHAT')) return 'messageSquare';
    return 'file';
  }

  function formatDate(isoString: string) {
    try {
      const d = new Date(isoString);
      return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
    } catch {
      return isoString;
    }
  }

  const overallMastery = overview?.overall_mastery_percentage !== null && overview?.overall_mastery_percentage !== undefined
    ? Math.round(overview.overall_mastery_percentage)
    : 0;

  const coveredPct = useMemo(() => syllabusCovered(subjects), [subjects]);
  const accuracyPct = useMemo(
    () => practiceAccuracy({ overview, subjects }),
    [overview, subjects]
  );
  const streak = useMemo(
    () => studyStreak(cachedSummary?.current_streak ?? user?.current_streak ?? 0),
    [cachedSummary?.current_streak, user?.current_streak]
  );

  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">ACADEMIC MASTERY & PROGRESS</span>
          <h1>Your Academic Progress</h1>
          <p>Verified, evidence-based tracking across Practice Competency, Topic Coverage, PYQ Readiness, and Weak Topic Recovery.</p>
        </div>
        <Link to="/practice" className="outline-btn">
          <Icon name="target" /> Practice Questions
        </Link>
      </div>

      {error && (
        <div className="home-error-banner" role="alert" style={{ marginBottom: '20px' }}>
          <div className="home-error-msg">
            <Icon name="help" size={16} />
            <span>{error}</span>
          </div>
        </div>
      )}

      {loading ? (
        <div style={{ display: 'grid', gap: 16 }}>
          <div style={{ height: 160, background: 'var(--panel)', borderRadius: 16, border: '1px solid var(--line)', animation: 'pulse 1.5s infinite' }} />
          <div style={{ height: 240, background: 'var(--panel)', borderRadius: 16, border: '1px solid var(--line)' }} />
        </div>
      ) : (
        <>
          {/* Top Overview Grid */}
          <div className="analytics-grid">
            <div className="analytics-hero">
              <div
                className="ring large"
                style={{
                  background:
                    overallMastery > 0
                      ? `conic-gradient(var(--accent) ${overallMastery}%, var(--line) 0)`
                      : 'var(--panel3)',
                }}
              >
                <span>{overallMastery}%</span>
                <small>Mastery</small>
              </div>
              <div>
                <h2>
                  {subjects.length > 0
                    ? `${subjects.length} Active KTU Subject${subjects.length > 1 ? 's' : ''}`
                    : 'Start Learning'}
                </h2>
                <p>
                  Overall Semester Academic Mastery is calculated as the average across your active semester subjects, weighted by practice competency, topic coverage, and remediation.
                </p>
                <div style={{ display: 'flex', gap: 12, alignItems: 'center', marginTop: 10 }}>
                  <Link to="/practice" className="primary-btn">
                    {overview?.weak_topics_count ? 'Practice Weak Areas' : 'Start Practice'}
                  </Link>
                  <span style={{ fontSize: 12, color: 'var(--muted)' }}>
                    Avg accuracy: <b>{accuracyPct !== null ? `${accuracyPct}%` : '—'}</b>
                  </span>
                </div>
              </div>
            </div>

            <div className="metric-card">
              <Icon name="spark" />
              <b>{coveredPct !== null ? `${coveredPct}%` : '—'}</b>
              <span>Syllabus Covered</span>
              <small>{overview?.topics_studied ?? 0} topics studied</small>
            </div>

            <div className="metric-card">
              <Icon name="target" />
              <b>{accuracyPct !== null ? `${accuracyPct}%` : '—'}</b>
              <span>Practice Accuracy</span>
              <small>{overview?.quizzes_completed ?? 0} knowledge checks</small>
            </div>

            <div className="metric-card">
              <Icon name="flame" />
              <b>{streak > 0 ? `${streak} day${streak === 1 ? '' : 's'}` : '—'}</b>
              <span>Study Streak</span>
              <small>{overview?.tasks_completed ?? 0} tasks completed</small>
            </div>
          </div>

          {/* Subject Progress Table with 4 Pillars */}
          <div className="progress-table" style={{ marginTop: '28px' }}>
            <div className="section-header">
              <div>
                <h2>Subject Mastery & Breakdown</h2>
                <p>Comprehensive 4-pillar academic evidence: Practice Competency (40%), Topic Coverage (30%), PYQ Readiness (20%), and Weak Topic Recovery (10%).</p>
              </div>
            </div>

            {subjects.length === 0 ? (
              <p style={{ color: 'var(--muted)', fontSize: '12px', padding: '16px 0' }}>
                No KTU subjects available yet for your branch and semester.
              </p>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
                {subjects.map((s) => {
                  const isActive = s.status === 'ACTIVE';
                  const mastery = Math.round(s.mastery_percentage ?? 0);
                  const practiceAcc = Math.round(s.practice_competency ?? 0);
                  const topicCov = Math.round(s.topic_coverage ?? 0);
                  const weakRecov = Math.round(s.weak_topic_recovery ?? 100);

                  const masteryColor =
                    mastery >= 75 ? 'var(--green)' : mastery >= 40 ? 'var(--accent)' : 'var(--muted)';

                  return (
                    <div
                      key={s.subject_id}
                      style={{
                        background: 'var(--panel)',
                        borderRadius: 14,
                        border: '1px solid var(--line)',
                        padding: '18px 20px',
                        display: 'flex',
                        flexDirection: 'column',
                        gap: 14,
                      }}
                    >
                      {/* Header Row */}
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 12 }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
                          <span
                            className="mini-subject"
                            style={{
                              background: isActive ? 'var(--accent)' : 'var(--panel3)',
                              color: isActive ? '#fff' : 'var(--muted)',
                              fontWeight: 700,
                            }}
                          >
                            {s.subject_code.slice(0, 3)}
                          </span>
                          <div>
                            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                              <b style={{ fontSize: 16 }}>{s.subject_code} — {s.subject_name}</b>
                              <span className={`status-pill ${isActive ? 'active' : 'not-started'}`}>
                                {isActive ? 'Active' : 'Available'}
                              </span>
                            </div>
                            <small style={{ color: 'var(--muted)', fontSize: 12 }}>
                              {s.topics_studied} topics studied · {s.quizzes_completed || s.practice_attempts || 0} practice sessions
                            </small>
                          </div>
                        </div>

                        {/* Mastery Gauge */}
                        <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
                          <div style={{ textAlign: 'right' }}>
                            <span style={{ fontSize: 10, color: 'var(--muted)', textTransform: 'uppercase', letterSpacing: '0.05em', fontWeight: 600 }}>
                              Demonstrated Mastery
                            </span>
                            <div style={{ fontSize: 22, fontWeight: 800, color: masteryColor }}>
                              {mastery}%
                            </div>
                          </div>
                          <Link
                            to={`/practice`}
                            className="outline-btn"
                            style={{ padding: '6px 12px', fontSize: 12, display: 'inline-flex', alignItems: 'center', gap: 4 }}
                          >
                            <Icon name="target" size={13} />
                            <span>Practice</span>
                          </Link>
                        </div>
                      </div>

                      {/* 4 Pillars Breakdown Bar */}
                      <div
                        style={{
                          display: 'grid',
                          gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))',
                          gap: 10,
                          padding: '12px 14px',
                          background: 'var(--panel2)',
                          borderRadius: 10,
                          border: '1px solid var(--line)',
                        }}
                      >
                        <div>
                          <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, color: 'var(--muted)' }}>
                            <span>Practice Accuracy (40%)</span>
                            <b>{practiceAcc}%</b>
                          </div>
                          <div className="progress-track" style={{ height: 4, marginTop: 4 }}>
                            <div className="progress-fill" style={{ width: `${practiceAcc}%`, background: 'var(--accent)' }} />
                          </div>
                        </div>

                        <div>
                          <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, color: 'var(--muted)' }}>
                            <span>Topic Coverage (30%)</span>
                            <b>{topicCov}%</b>
                          </div>
                          <div className="progress-track" style={{ height: 4, marginTop: 4 }}>
                            <div className="progress-fill" style={{ width: `${topicCov}%`, background: 'var(--accent)' }} />
                          </div>
                        </div>

                        <div>
                          <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, color: 'var(--muted)' }}>
                            <span>PYQ Readiness (20%)</span>
                            <b>{s.pyq_available === false ? 'Redistributed' : `${Math.round(s.pyq_readiness ?? 0)}%`}</b>
                          </div>
                          <div className="progress-track" style={{ height: 4, marginTop: 4 }}>
                            <div
                              className="progress-fill"
                              style={{
                                width: s.pyq_available === false ? '100%' : `${Math.round(s.pyq_readiness ?? 0)}%`,
                                background: s.pyq_available === false ? 'var(--line)' : 'var(--accent)',
                              }}
                            />
                          </div>
                        </div>

                        <div>
                          <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, color: 'var(--muted)' }}>
                            <span>Weak Recovery (10%)</span>
                            <b>{weakRecov}%</b>
                          </div>
                          <div className="progress-track" style={{ height: 4, marginTop: 4 }}>
                            <div className="progress-fill" style={{ width: `${weakRecov}%`, background: 'var(--green)' }} />
                          </div>
                        </div>
                      </div>

                      {s.pyq_available === false && (
                        <span style={{ fontSize: 11, color: 'var(--muted)', fontStyle: 'italic' }}>
                          ℹ️ No authentic KTU PYQ uploaded yet for this subject. PYQ weight is safely redistributed across practice and topic coverage.
                        </span>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {/* Secondary Intelligence: Recommended Next Learning Action */}
          {nextAction && nextAction.has_recommendation && nextAction.topic ? (
            <div className="analytics-hero" style={{ marginTop: '22px', borderLeft: nextAction.priority === 'HIGH' ? '4px solid #ff453a' : '4px solid #1683ff', borderRadius: '16px' }}>
              <div style={{ flex: 1 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '8px' }}>
                  <span className="eyebrow" style={{ color: nextAction.priority === 'HIGH' ? '#ff453a' : '#1683ff', margin: 0 }}>
                    RECOMMENDED NEXT
                  </span>
                  <span className={`status-pill ${nextAction.priority === 'HIGH' ? 'review' : nextAction.priority === 'MEDIUM' ? 'active' : 'not-started'}`}>
                    {nextAction.priority} PRIORITY
                  </span>
                  <span style={{ fontSize: '11px', color: 'var(--muted)', marginLeft: 'auto' }}>
                    ⏱ ~{nextAction.estimated_minutes || 15} min
                  </span>
                </div>
                <h2 style={{ fontSize: '20px', margin: '4px 0 6px' }}>
                  {nextAction.subject_code ? `${nextAction.subject_code} · ` : ''}{nextAction.topic}
                </h2>
                <p style={{ color: 'var(--muted)', fontSize: '13px', marginBottom: '14px', lineHeight: 1.4 }}>
                  "{nextAction.reason}"
                </p>
                <div style={{ display: 'flex', gap: '10px', alignItems: 'center', flexWrap: 'wrap' }}>
                  {nextAction.suggested_activity === 'QUIZ' ? (
                    <Link to="/practice" className="primary-btn">
                      <Icon name="target" /> Start Practice
                    </Link>
                  ) : (
                    <Link to={`/assistant?topic=${encodeURIComponent(nextAction.topic)}`} className="primary-btn">
                      <Icon name="messageSquare" /> Study Topic in Assistant
                    </Link>
                  )}
                  <span style={{ fontSize: '12px', color: 'var(--muted)' }}>
                    Suggested activity: <b>{nextAction.suggested_activity}</b>
                  </span>
                </div>
              </div>
            </div>
          ) : overview?.recommendations && overview.recommendations.length > 0 ? (
            <div className="info-banner" style={{ marginTop: '22px' }}>
              <div>
                <span className="eyebrow" style={{ color: '#1683ff' }}>ACADEMIC RECOMMENDATION</span>
                <h3 style={{ marginTop: '4px', fontSize: '14px' }}>Recommended Study Action</h3>
                <p style={{ marginTop: '2px', fontSize: '12px' }}>{overview.recommendations[0]}</p>
              </div>
              <Link to="/practice" className="primary-btn">
                Review in Practice →
              </Link>
            </div>
          ) : null}

          {/* Secondary Intelligence: For You - Personalized Recommendations */}
          {recommendations.length > 0 && (
            <div className="progress-table" style={{ marginTop: '28px' }}>
              <div className="section-header">
                <div>
                  <h2 style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                    <span style={{ color: '#1683ff', display: 'inline-flex' }}>
                      <Icon name="sparkles" size={18} />
                    </span>
                    For You
                  </h2>
                  <p>Personalized learning recommendations prioritized deterministically by your KTU study history.</p>
                </div>
              </div>

              <div className="progress-topics-grid">
                {recommendations.map((rec, i) => {
                  const isHigh = rec.priority === 'HIGH';
                  return (
                    <div key={i} className={`progress-topic-card ${isHigh ? 'needs-review' : ''}`}>
                      <div className="progress-topic-top">
                        <span style={{ color: 'var(--muted)', fontWeight: 600 }}>
                          {rec.subject_code ? `${rec.subject_code} ` : ''}
                          {rec.module ? `• ${rec.module}` : ''}
                        </span>
                        <span className={`status-pill ${isHigh ? 'review' : rec.priority === 'MEDIUM' ? 'active' : 'not-started'}`}>
                          {rec.priority}
                        </span>
                      </div>
                      <h4>{rec.topic}</h4>
                      <p>{rec.reason}</p>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 'auto', paddingTop: '8px' }}>
                        <span style={{ fontSize: '11px', color: 'var(--muted)', fontWeight: 500 }}>
                          ~{rec.estimated_minutes} min • {rec.suggested_activity}
                        </span>
                        {rec.suggested_activity === 'QUIZ' ? (
                          <Link to="/practice" className="outline-btn" style={{ padding: '6px 10px', fontSize: '11px' }}>
                            Quiz →
                          </Link>
                        ) : (
                          <Link to={`/assistant?topic=${encodeURIComponent(rec.topic || '')}`} className="outline-btn" style={{ padding: '6px 10px', fontSize: '11px' }}>
                            Study →
                          </Link>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* Secondary Intelligence: 7-Day Study Plan */}
          {studyPlan && studyPlan.days && studyPlan.days.length > 0 && (
            <div className="progress-table" style={{ marginTop: '28px' }}>
              <div className="section-header">
                <div>
                  <h2 style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                    <span style={{ color: '#30d158', display: 'inline-flex' }}>
                      <Icon name="calendar" size={18} />
                    </span>
                    7-Day Study Plan
                  </h2>
                  <p>A deterministic, day-by-day learning schedule grounded in your KTU curriculum.</p>
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(260px, 1fr))', gap: '12px' }}>
                {studyPlan.days.map((day) => (
                  <div
                    key={day.day}
                    className="progress-topic-card"
                    style={{ background: 'var(--panel2)', borderRadius: '12px', padding: '14px', border: '1px solid var(--border)' }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px' }}>
                      <span style={{ fontSize: '11px', fontWeight: 700, color: '#1683ff', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                        Day {day.day}
                      </span>
                      <span className="status-pill active" style={{ fontSize: '10px', padding: '2px 6px' }}>
                        {day.activity}
                      </span>
                    </div>
                    <div style={{ fontWeight: 600, fontSize: '13px', color: 'var(--fg)', marginBottom: '4px' }}>
                      {day.subject_code} · {day.topic}
                    </div>
                    {day.reason && (
                      <p style={{ fontSize: '11px', color: 'var(--muted)', margin: '0 0 10px', lineHeight: 1.4 }}>
                        {day.reason}
                      </p>
                    )}
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 'auto', paddingTop: '6px' }}>
                      <span style={{ fontSize: '10px', color: 'var(--muted)' }}>
                        ⏱ {day.estimated_minutes} min
                      </span>
                      {day.activity === 'QUIZ' ? (
                        <Link to="/practice" className="outline-btn" style={{ padding: '4px 8px', fontSize: '10px' }}>
                          Practice →
                        </Link>
                      ) : (
                        <Link to={`/assistant?topic=${encodeURIComponent(day.topic)}`} className="outline-btn" style={{ padding: '4px 8px', fontSize: '10px' }}>
                          Study →
                        </Link>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Secondary Intelligence: Topics to Review Section */}
          {weakTopics.length > 0 && (
            <div className="progress-table" style={{ marginTop: '28px' }}>
              <div className="section-header">
                <div>
                  <h2 style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                    <span style={{ color: '#ff9f0a', display: 'inline-flex' }}>
                      <Icon name="flame" size={18} />
                    </span>
                    Topics to Review
                  </h2>
                  <p>Flagged deterministically from recent knowledge check evaluations.</p>
                </div>
              </div>

              <div className="progress-topics-grid">
                {weakTopics.map((wt, i) => (
                  <div key={i} className="progress-topic-card needs-review">
                    <div className="progress-topic-top">
                      <span style={{ color: 'var(--muted)', fontWeight: 600 }}>
                        {wt.subject_code ? `${wt.subject_code} ` : ''}
                        {wt.module ? `• ${wt.module}` : ''}
                      </span>
                      <span className="status-pill review">Needs Review</span>
                    </div>
                    <h4>{wt.topic}</h4>
                    <p>{wt.reason}</p>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 'auto', paddingTop: '8px' }}>
                      {wt.quiz_average_percentage !== null && wt.quiz_average_percentage !== undefined && (
                        <span style={{ fontSize: '11px', color: '#ff9f0a', fontWeight: 600 }}>
                          Score: {wt.quiz_average_percentage}%
                        </span>
                      )}
                      <Link to="/practice" className="outline-btn" style={{ padding: '6px 10px', fontSize: '11px', marginLeft: 'auto' }}>
                        Practice →
                      </Link>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Recent Learning Activity Feed */}
          {recentActivities.length > 0 && (
            <div className="progress-table" style={{ marginTop: '28px' }}>
              <div className="section-header">
                <div>
                  <h2>Recent Learning Activity</h2>
                  <p>Chronological feed of verified academic interactions and completed study sessions.</p>
                </div>
              </div>

              <div className="recent-activity-list">
                {recentActivities.map((act) => (
                  <div key={act.id} className="recent-activity-row">
                    <div className="recent-activity-icon">
                      <Icon name={getActivityIcon(act.activity_type)} size={18} />
                    </div>
                    <div className="recent-activity-info">
                      <b>{act.topic || act.query || act.activity_type}</b>
                      <small>
                        {act.subject_code ? `${act.subject_code} • ` : ''}
                        {act.module ? `${act.module} • ` : ''}
                        {act.activity_type} via {act.source}
                      </small>
                    </div>
                    <span className="recent-activity-time">{formatDate(act.created_at)}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      )}
    </>
  );
}
