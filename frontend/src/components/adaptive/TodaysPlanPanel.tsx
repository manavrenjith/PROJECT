import { useState } from 'react';
import { Icon } from '../Icons';
import type { AdaptivePlanItemResponse, AdaptivePlanV2Response } from '../../types';

export interface TodaysPlanPanelProps {
  plan: AdaptivePlanV2Response | null;
  loading: boolean;
  error: string | null;
  minutesBudget: number;
  onMinutesChange: (minutes: number) => void;
  onStartItem: (item: AdaptivePlanItemResponse) => void;
}

const MINUTE_OPTIONS = [20, 45, 90];

function formatActivityLabel(name: string): string {
  return name.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

export default function TodaysPlanPanel({
  plan,
  loading,
  error,
  minutesBudget,
  onMinutesChange,
  onStartItem,
}: TodaysPlanPanelProps) {
  const [expandedKeys, setExpandedKeys] = useState<Record<string, boolean>>({});

  function toggleWhy(key: string) {
    setExpandedKeys((prev) => ({ ...prev, [key]: !prev[key] }));
  }

  return (
    <section className="adaptive-section" aria-labelledby="todays-plan-heading">
      <div className="adaptive-section-header">
        <div>
          <span className="eyebrow" style={{ margin: 0 }}>EXAM-AWARE STUDY PLAN</span>
          <h2 id="todays-plan-heading" style={{ margin: '4px 0 4px', fontSize: 19 }}>
            Today&apos;s Recommended Plan
          </h2>
          <p style={{ margin: 0, fontSize: 13, color: 'var(--muted)' }}>
            Prioritizes concepts with the highest expected exam marks gained per study minute.
          </p>
        </div>

        <div className="adaptive-budget-group" role="group" aria-label="Study time budget">
          <span style={{ fontSize: 12, color: 'var(--muted)', fontWeight: 600 }}>Budget:</span>
          {MINUTE_OPTIONS.map((m) => {
            const active = minutesBudget === m;
            return (
              <button
                key={m}
                type="button"
                className={`adaptive-chip-btn ${active ? 'active' : ''}`}
                aria-pressed={active}
                onClick={() => onMinutesChange(m)}
              >
                {m} min
              </button>
            );
          })}
        </div>
      </div>

      {loading && !plan ? (
        <div className="adaptive-card" aria-busy="true">
          <p style={{ margin: 0, color: 'var(--muted)', fontSize: 13 }}>Building today&apos;s study plan...</p>
        </div>
      ) : error ? (
        <div className="adaptive-card">
          <div className="explanation" style={{ borderColor: 'var(--danger)', background: 'var(--danger-subtle)' }}>
            <b style={{ color: 'var(--danger)' }}>Unable to load plan</b>
            <p>{error}</p>
          </div>
        </div>
      ) : !plan ? null : (
        <>
          {plan.fallback_used && (
            <div className="adaptive-info-banner" role="status" data-testid="plan-fallback-banner">
              <Icon name="lightbulb" size={17} style={{ color: 'var(--muted)', flexShrink: 0 }} />
              <div>
                <strong>Using the standard recommendations until you have more history.</strong>
                {plan.reason && <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 2 }}>{plan.reason}</div>}
              </div>
            </div>
          )}

          {!plan.fallback_used && (
            <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginBottom: 12, fontSize: 12, color: 'var(--muted)' }}>
              <span className="adaptive-pill accent">
                {Math.round(plan.minutes_used)} / {Math.round(plan.minutes_budget)} min planned
              </span>
              <span className="adaptive-pill green">
                +{plan.total_expected_marks_gained.toFixed(2)} expected exam marks
              </span>
              <span className="adaptive-pill muted">
                Weights confidence: {plan.weights_confidence} ({plan.weights_papers_count} papers)
              </span>
            </div>
          )}

          {!plan.fallback_used &&
            plan.minutes_budget > 0 &&
            plan.minutes_used < plan.minutes_budget / 2 &&
            plan.items.length > 0 && (
              <p data-testid="plan-partial-notice" style={{ margin: '0 0 12px', fontSize: 12, color: 'var(--muted)' }}>
                Only {plan.items.length} {plan.items.length === 1 ? 'concept has' : 'concepts have'} enough data to plan right now.
              </p>
            )}

          {plan.items.length === 0 ? (
            <div className="adaptive-card">
              <p style={{ margin: 0, fontSize: 13, color: 'var(--muted)' }}>
                {plan.reason || 'No study items fit the selected budget or all topics are currently well covered.'}
              </p>
            </div>
          ) : (
            <div className="adaptive-plan-grid">
              {plan.items.map((item, idx) => {
                const itemKey = `${item.concept_key || item.display_name}_${idx}`;
                const isExpanded = Boolean(expandedKeys[itemKey]);
                const isScheduler = !plan.fallback_used && item.p_exam_before !== null && item.p_exam_before !== undefined;

                return (
                  <article key={itemKey} className="adaptive-card adaptive-plan-card">
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 10 }}>
                      <div>
                        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 6 }}>
                          {item.module && <span className="adaptive-pill muted">{item.module}</span>}
                          <span className="adaptive-pill accent">
                            {formatActivityLabel(item.activity_name)} · {Math.round(item.minutes)} min
                          </span>
                        </div>
                        <h3 style={{ margin: 0, fontSize: 16 }}>{item.display_name}</h3>
                      </div>

                      {isScheduler && (
                        <span className="adaptive-gain-badge" title="Expected exam marks gained">
                          +{item.expected_marks_gained.toFixed(2)} marks
                        </span>
                      )}
                    </div>

                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, marginTop: 14, flexWrap: 'wrap' }}>
                      <button
                        type="button"
                        className="outline-btn"
                        aria-expanded={isExpanded}
                        aria-controls={`why-${itemKey}`}
                        onClick={() => toggleWhy(itemKey)}
                        style={{ padding: '7px 12px', fontSize: 12, display: 'inline-flex', alignItems: 'center', gap: 6 }}
                      >
                        <Icon name="help" size={14} />
                        <span>Why this?</span>
                      </button>

                      <button
                        type="button"
                        className={idx === 0 ? 'primary-btn' : 'outline-btn'}
                        onClick={() => onStartItem(item)}
                        style={{ padding: '8px 14px', fontSize: 12, display: 'inline-flex', alignItems: 'center', gap: 6 }}
                      >
                        <Icon name="play" size={14} />
                        <span>Start</span>
                      </button>
                    </div>

                    {isExpanded && (
                      <div id={`why-${itemKey}`} className="adaptive-why-box">
                        <p style={{ margin: '0 0 8px', fontSize: 12, lineHeight: 1.5 }}>{item.reason}</p>
                        {isScheduler && (
                          <dl className="adaptive-why-stats">
                            <div>
                              <dt>Recall now</dt>
                              <dd>
                                {item.predicted_recall_now !== null && item.predicted_recall_now !== undefined
                                  ? `${Math.round(item.predicted_recall_now * 100)}%`
                                  : '—'}
                              </dd>
                            </div>
                            <div>
                              <dt>Last practiced</dt>
                              <dd>
                                {item.days_since_last_practice !== null && item.days_since_last_practice !== undefined
                                  ? `${item.days_since_last_practice.toFixed(1)}d ago`
                                  : 'Never'}
                              </dd>
                            </div>
                            <div>
                              <dt>Exam recall</dt>
                              <dd>
                                {Math.round((item.p_exam_before ?? 0) * 100)}% → {Math.round((item.p_exam_after ?? 0) * 100)}%
                              </dd>
                            </div>
                            <div>
                              <dt>Exam weight</dt>
                              <dd>
                                {item.weight.toFixed(1)} marks ({item.weight_papers_count} papers)
                              </dd>
                            </div>
                          </dl>
                        )}
                      </div>
                    )}
                  </article>
                );
              })}
            </div>
          )}
        </>
      )}
    </section>
  );
}
