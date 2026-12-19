import { Icon } from '../Icons';
import { formatExamDateCopy } from '../../utils/examDateStorage';
import type { MasterySummaryResponse } from '../../types';

export interface MasteryDashboardPanelProps {
  summary: MasterySummaryResponse | null;
  loading: boolean;
  error: string | null;
  storedExamDate: string | null;
  storageWarning: string | null;
  onExamDateChange: (nextDate: string | null) => void;
  onStartPractice?: () => void;
}

export default function MasteryDashboardPanel({
  summary,
  loading,
  error,
  storedExamDate,
  storageWarning,
  onExamDateChange,
  onStartPractice,
}: MasteryDashboardPanelProps) {
  if (loading && !summary) {
    return (
      <section className="adaptive-card" aria-busy="true" aria-label="Projected exam mastery">
        <div style={{ height: 140, display: 'grid', placeItems: 'center', color: 'var(--muted)', fontSize: 13 }}>
          Loading mastery summary...
        </div>
      </section>
    );
  }

  if (error) {
    return (
      <section className="adaptive-card" aria-label="Projected exam mastery">
        <div className="explanation" style={{ borderColor: 'var(--danger)', background: 'var(--danger-subtle)' }}>
          <b style={{ color: 'var(--danger)' }}>Could not load mastery summary</b>
          <p>{error}</p>
        </div>
      </section>
    );
  }

  if (!summary) return null;

  const isOk = summary.reliability === 'ok' && summary.projected_score !== null && summary.projected_score !== undefined;
  const isInsufficient = summary.reliability === 'insufficient_evidence';
  const isNoWeights = summary.reliability === 'no_weights';

  const approxScore = isOk ? Math.round(summary.projected_score as number) : null;
  const availMarks = summary.available_marks ? Math.round(summary.available_marks) : null;
  const sharePct =
    isOk && summary.projected_share !== null && summary.projected_share !== undefined
      ? Math.round(summary.projected_share * 100)
      : 0;

  const minEvents = Math.max(1, summary.min_events_required || 20);
  const eventsDone = Math.max(0, summary.student_events_count || 0);
  const isEmpty = isInsufficient && eventsDone === 0;
  const remainingEvents = Math.max(0, minEvents - eventsDone);
  const evidencePct = Math.min(100, Math.round((eventsDone / minEvents) * 100));

  const xpCap = Math.max(1, summary.daily_xp_cap || 100);
  const xpPct = Math.min(100, Math.round(((summary.mastery_xp_today || 0) / xpCap) * 100));

  return (
    <section className="adaptive-section" aria-labelledby="mastery-heading">
      <div className="adaptive-hero-card">
        <div className="adaptive-hero-left">
          <div
            className="ring large"
            role="img"
            aria-label={
              isOk
                ? `Projected exam score about ${approxScore}${availMarks ? ` out of ${availMarks}` : ''}`
                : isInsufficient
                ? `Projected exam score locked: ${remainingEvents} more answers needed`
                : 'Projected exam score unavailable without past-paper weights'
            }
            style={{
              background: isOk ? 'transparent' : 'var(--panel3)',
              flexShrink: 0,
            }}
          >
            {isOk && (() => {
              const r = 50.5;
              const circ = 2 * Math.PI * r;
              const offset = circ * (1 - Math.max(0, Math.min(100, sharePct)) / 100);
              return (
                <svg
                  width={110}
                  height={110}
                  viewBox="0 0 110 110"
                  aria-hidden="true"
                  style={{ position: 'absolute', inset: 0, transform: 'rotate(-90deg)' }}
                >
                  <circle cx={55} cy={55} r={r} fill="none" stroke="var(--line)" strokeWidth={9} />
                  <circle
                    cx={55}
                    cy={55}
                    r={r}
                    fill="none"
                    stroke="var(--accent)"
                    strokeWidth={9}
                    strokeDasharray={circ}
                    strokeDashoffset={offset}
                  />
                </svg>
              );
            })()}
            {isOk ? (
              <>
                <em
                  style={{
                    position: 'absolute',
                    zIndex: 2,
                    transform: 'translateY(-22px)',
                    fontStyle: 'normal',
                    fontSize: 9,
                    textTransform: 'uppercase',
                    letterSpacing: '0.06em',
                    color: 'var(--muted)',
                  }}
                >
                  about
                </em>
                <span data-testid="projected-score-value">{approxScore}</span>
                <small>{availMarks ? `/ ${availMarks} marks` : `${sharePct}%`}</small>
              </>
            ) : (
              <>
                <span style={{ fontSize: 16 }} data-testid="projected-score-locked">—</span>
                <small style={{ fontSize: 10 }}>{isNoWeights ? 'No weights' : 'Locked'}</small>
              </>
            )}
          </div>

          <div style={{ minWidth: 0, flex: 1 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginBottom: 4 }}>
              <span className="eyebrow" style={{ margin: 0 }}>PROJECTED EXAM SCORE</span>
              {summary.assumed_exam_date ? (
                <span className="adaptive-pill muted" title="Default +21 day exam horizon">
                  Assumed date
                </span>
              ) : (
                <span className="adaptive-pill accent">Custom exam date</span>
              )}
            </div>

            <h2 id="mastery-heading" style={{ margin: '0 0 6px', fontSize: 20 }}>
              {isOk
                ? `about ${approxScore} marks (${sharePct}% of available marks)`
                : isInsufficient
                ? 'Keep practising to unlock your projected score'
                : 'Past-paper weights unavailable for this subject'}
            </h2>

            {isInsufficient && (
              <div style={{ margin: '10px 0 8px' }} data-testid="insufficient-evidence-progress">
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 6 }}>
                  <span style={{ fontWeight: 600 }}>
                    {remainingEvents > 0
                      ? `${remainingEvents} more answer${remainingEvents === 1 ? '' : 's'} to unlock your projected score`
                      : 'Unlocking projection...'}
                  </span>
                  <span style={{ color: 'var(--muted)' }}>
                    {eventsDone} of {minEvents} answers
                  </span>
                </div>
                <div
                  className="progress-track"
                  role="progressbar"
                  aria-valuenow={eventsDone}
                  aria-valuemin={0}
                  aria-valuemax={minEvents}
                  aria-label="Answers needed to unlock projected exam score"
                  style={{ background: 'var(--line)' }}
                >
                  <div className="progress-fill" style={{ width: `${evidencePct}%`, background: 'var(--accent)' }} />
                </div>
                {isEmpty && onStartPractice && (
                  <div style={{ marginTop: 14 }}>
                    <button type="button" className="primary-btn" onClick={onStartPractice}>
                      Start practice
                    </button>
                  </div>
                )}
              </div>
            )}

            {isNoWeights && (
              <p style={{ margin: '6px 0', fontSize: 13, color: 'var(--muted)', lineHeight: 1.5 }} data-testid="no-weights-notice">
                Reviewed past-paper concept weights are not available for this subject yet, so a weighted score projection cannot be computed.
              </p>
            )}

            <p style={{ margin: '6px 0 0', fontSize: 12, color: 'var(--muted)', lineHeight: 1.5 }}>
              {summary.uncertainty_note}
            </p>
          </div>
        </div>

        {/* Browser-only Exam Date Picker */}
        <div className="adaptive-date-box">
          <label htmlFor="adaptive-exam-date" style={{ display: 'block', fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.05em', color: 'var(--muted)', marginBottom: 6 }}>
            Target Exam Date
          </label>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <input
              id="adaptive-exam-date"
              type="date"
              value={storedExamDate ?? summary.exam_date}
              onChange={(e) => onExamDateChange(e.target.value || null)}
              className="adaptive-date-input"
              aria-describedby="exam-date-storage-note"
            />
            {storedExamDate && (
              <button
                type="button"
                className="outline-btn"
                style={{ padding: '6px 10px', fontSize: 11 }}
                onClick={() => onExamDateChange(null)}
              >
                Use assumed
              </button>
            )}
          </div>
          <small id="exam-date-storage-note" style={{ display: 'block', marginTop: 6, fontSize: 11, color: 'var(--muted)' }}>
            Stored in this browser only (
            {summary.assumed_exam_date
              ? `using assumed ${formatExamDateCopy(summary.exam_date)}`
              : `set to ${formatExamDateCopy(summary.exam_date)}`}
            ).
          </small>
          {storageWarning && (
            <small role="status" style={{ display: 'block', marginTop: 4, fontSize: 11, color: 'var(--warning)' }}>
              {storageWarning}
            </small>
          )}
        </div>
      </div>

      {!isEmpty && (
        <>
          {/* Key Metrics Row */}
          <div className="adaptive-metrics-grid">
            <div className="adaptive-card">
              <div className="adaptive-card-head">
                <Icon name="flame" size={18} style={{ color: 'var(--muted)' }} />
                <span>Review-Day Streak</span>
              </div>
              <div className="adaptive-metric-val">
                {summary.streak.current_streak} <small>day{summary.streak.current_streak === 1 ? '' : 's'}</small>
              </div>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 6 }}>
                <span className={summary.streak.freezes_available > 0 ? 'adaptive-pill warning' : 'adaptive-pill muted'}>
                  {summary.streak.freezes_available} / 2 freezes ready
                </span>
                <span className="adaptive-pill muted">
                  {summary.streak.total_review_days} total review days
                </span>
              </div>
              <p className="adaptive-subnote">
                A review day counts when you answer at least one question on a concept whose predicted recall was below 80%. Earn 1 freeze per 7 review days (max 2).
              </p>
            </div>

            <div className="adaptive-card">
              <div className="adaptive-card-head">
                <Icon name="zap" size={18} style={{ color: 'var(--muted)' }} />
                <span>Mastery XP Today</span>
              </div>
              <div className="adaptive-metric-val">
                {summary.mastery_xp_today} <small>/ {summary.daily_xp_cap} cap</small>
              </div>
              <div className="progress-track" style={{ height: 6, marginTop: 8 }}>
                <div className="progress-fill" style={{ width: `${xpPct}%`, background: 'var(--accent)' }} />
              </div>
              <p className="adaptive-subnote">
                {summary.mastery_xp_total} total mastery XP earned from learning gains (damped by hints).
              </p>
            </div>

            <div className="adaptive-card">
              <div className="adaptive-card-head">
                <Icon name="award" size={18} style={{ color: 'var(--muted)' }} />
                <span>Mastered Concepts</span>
              </div>
              <div className="adaptive-metric-val">
                {summary.mastered_concepts_count}
              </div>
              <p className="adaptive-subnote">
                Concepts reaching mastery ≥ 90%, predicted recall ≥ 80%, and at least 5 logged answers.
              </p>
            </div>

            <div className="adaptive-card">
              <div className="adaptive-card-head">
                <Icon name="target" size={18} style={{ color: 'var(--muted)' }} />
                <span>Confidence Calibration</span>
              </div>
              {summary.calibration ? (
                <>
                  <div className="adaptive-metric-val">
                    {Math.round(summary.calibration.score * 100)}%{' '}
                    <small>{summary.calibration.is_calibrated ? 'Calibrated' : 'Building'}</small>
                  </div>
                  <p className="adaptive-subnote">
                    Calibration measures how closely your 1–5 confidence ratings match your actual accuracy over your last {summary.calibration.window_size} rated answers.
                  </p>
                </>
              ) : (
                <>
                  <div className="adaptive-metric-val" style={{ fontSize: 16 }}>
                    Rate your confidence on {summary.calibration_min_rated} answers to see this
                  </div>
                  <p className="adaptive-subnote">
                    {summary.rated_answers_count} / {summary.calibration_min_rated} rated so far. Calibration measures how closely your 1–5 confidence ratings match your actual accuracy.
                  </p>
                </>
              )}
            </div>
          </div>

          {/* Per-module breakdown + Recent Mastery Badges */}
          <div className="adaptive-two-col">
        {isOk && summary.per_module.length > 0 && (
          <div className="adaptive-card">
            <div className="adaptive-card-head" style={{ marginBottom: 12 }}>
              <Icon name="layers" size={18} style={{ color: 'var(--muted)' }} />
              <span>Projected Share by Module</span>
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              {summary.per_module.map((m) => {
                const modPct = Math.round(m.share * 100);
                const ready = m.share >= 0.7;
                return (
                  <div key={m.module}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 4 }}>
                      <span>
                        <strong>{m.module}</strong>{' '}
                        <span style={{ color: 'var(--muted)' }}>({m.concept_count} concepts)</span>
                      </span>
                      <span>
                        <b>{Math.round(m.projected_marks)}</b> / {Math.round(m.available_marks)} marks ({modPct}%)
                        {ready && <span style={{ color: 'var(--green)', marginLeft: 6 }}>Ready</span>}
                      </span>
                    </div>
                    <div className="progress-track" style={{ height: 7 }}>
                      <div
                        className="progress-fill"
                        style={{
                          width: `${Math.min(100, modPct)}%`,
                          background: ready ? 'var(--green)' : 'var(--accent)',
                        }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        <div className="adaptive-card">
          <div className="adaptive-card-head" style={{ marginBottom: 12 }}>
            <Icon name="graduation" size={18} style={{ color: 'var(--muted)' }} />
            <span>Recent Mastery Badges</span>
          </div>
          {summary.recent_badges.length === 0 ? (
            <p className="adaptive-subnote" style={{ margin: 0 }}>
              No mastery badges unlocked yet. Keep reviewing due concepts and rating your confidence to earn evidence-based milestones.
            </p>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              {summary.recent_badges.map((b) => (
                <div
                  key={b.id}
                  className="achievement-card unlocked"
                  style={{
                    padding: '12px 14px',
                    borderRadius: 12,
                    border: '1px solid var(--line)',
                    background: 'var(--surface)',
                    display: 'flex',
                    alignItems: 'center',
                    gap: 12,
                  }}
                >
                  <div
                    className="badge-icon"
                    style={{
                      width: 38,
                      height: 38,
                      borderRadius: 10,
                      display: 'grid',
                      placeItems: 'center',
                      background: 'var(--tint)',
                      color: 'var(--ink)',
                      flexShrink: 0,
                    }}
                  >
                    <Icon name="award" size={18} />
                  </div>
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                      <strong style={{ fontSize: 13 }}>{b.name}</strong>
                      <span className="adaptive-pill accent" style={{ fontSize: 10 }}>{b.rarity}</span>
                    </div>
                    <p style={{ margin: '2px 0 0', fontSize: 12, color: 'var(--muted)', lineHeight: 1.4 }}>
                      {b.description}
                    </p>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
          </div>
        </>
      )}
    </section>
  );
}
