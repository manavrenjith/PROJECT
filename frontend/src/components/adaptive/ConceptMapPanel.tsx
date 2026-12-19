import { useEffect, useMemo, useState } from 'react';
import { Icon } from '../Icons';
import { formatExamDateCopy } from '../../utils/examDateStorage';
import type { AdaptiveConceptsResponse, ConceptViewItem } from '../../types';

export interface ConceptMapPanelProps {
  data: AdaptiveConceptsResponse | null;
  loading: boolean;
  error: string | null;
  onStartConcept?: (concept: ConceptViewItem) => void;
}

type SortKey = 'recall_asc' | 'weight_desc' | 'due_asc' | 'name_asc';

function getRecallStatus(item: ConceptViewItem): {
  label: string;
  cue: string;
  tone: 'strong' | 'review' | 'urgent' | 'unseen';
  color: string;
} {
  if (!item.has_history) {
    return { label: 'Unseen', cue: '○ New', tone: 'unseen', color: 'var(--muted)' };
  }
  if (item.predicted_recall_now >= 0.8) {
    return { label: 'Strong', cue: 'Strong', tone: 'strong', color: 'var(--green)' };
  }
  if (item.predicted_recall_now >= 0.5) {
    return { label: 'Review soon', cue: '◐ Review', tone: 'review', color: 'var(--warning)' };
  }
  return { label: 'Urgent', cue: '▲ Urgent', tone: 'urgent', color: 'var(--danger)' };
}

function formatDueText(days: number | null | undefined): string {
  if (days === null || days === undefined) return 'Safe (>21d)';
  if (days <= 0) return 'Due now';
  return `Due in ${days.toFixed(1)}d`;
}

function ForgettingCurveSvg({
  concept,
  horizonDays,
  reviewThreshold,
  examDate,
}: {
  concept: ConceptViewItem;
  horizonDays: number;
  reviewThreshold: number;
  examDate: string;
}) {
  const width = 440;
  const height = 210;
  const padL = 42;
  const padR = 18;
  const padT = 18;
  const padB = 34;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;
  const maxDay = Math.max(1, horizonDays);

  const xFor = (d: number) => padL + (Math.min(maxDay, Math.max(0, d)) / maxDay) * plotW;
  const yFor = (r: number) => padT + (1 - Math.min(1, Math.max(0, r))) * plotH;

  const curvePoints = concept.forgetting_curve.length > 0
    ? concept.forgetting_curve
    : [{ day_offset: 0, recall: concept.predicted_recall_now }];

  const polyPoints = curvePoints.map((pt) => `${xFor(pt.day_offset).toFixed(1)},${yFor(pt.recall).toFixed(1)}`).join(' ');
  const firstPt = curvePoints[0];
  const lastPt = curvePoints[curvePoints.length - 1];
  const areaPoints = `${xFor(firstPt.day_offset).toFixed(1)},${yFor(0).toFixed(1)} ${polyPoints} ${xFor(lastPt.day_offset).toFixed(1)},${yFor(0).toFixed(1)}`;

  const threshY = yFor(reviewThreshold);
  const dueDay = concept.review_due_in_days;
  const hasDueMarker = dueDay !== null && dueDay !== undefined && dueDay >= 0 && dueDay <= maxDay;

  const examMarkerX = xFor(maxDay);
  const examMarkerY = yFor(concept.p_exam);

  const xTicks = Array.from(new Set([0, Math.round(maxDay / 3), Math.round((2 * maxDay) / 3), maxDay])).sort(
    (a, b) => a - b
  );

  return (
    <figure style={{ margin: 0 }}>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="forgetting-svg"
        role="img"
        aria-label={`Forgetting curve for ${concept.display_name} over ${horizonDays} days`}
      >
        <title>{`Predicted recall if you do not practise: ${concept.display_name}`}</title>

        {/* Horizontal gridlines */}
        {[0, 0.5, 0.8, 1.0].map((val) => {
          const y = yFor(val);
          const isThreshold = Math.abs(val - reviewThreshold) < 0.01;
          return (
            <g key={val}>
              <line
                x1={padL}
                x2={width - padR}
                y1={y}
                y2={y}
                stroke={isThreshold ? 'var(--warning)' : 'var(--line)'}
                strokeWidth={isThreshold ? 1.3 : 1}
                strokeDasharray={isThreshold ? '4 4' : undefined}
              />
              <text
                x={padL - 8}
                y={y + 3.5}
                textAnchor="end"
                fontSize="10"
                fill={isThreshold ? 'var(--warning)' : 'var(--muted)'}
              >
                {Math.round(val * 100)}%
              </text>
            </g>
          );
        })}

        {/* X axis ticks */}
        {xTicks.map((d) => (
          <g key={d}>
            <line x1={xFor(d)} x2={xFor(d)} y1={padT} y2={padT + plotH} stroke="var(--line)" strokeWidth="0.6" />
            <text x={xFor(d)} y={height - 10} textAnchor="middle" fontSize="10" fill="var(--muted)">
              {d === 0 ? 'Today' : `+${d}d`}
            </text>
          </g>
        ))}

        {/* Threshold label */}
        <text
          x={width - padR - 4}
          y={threshY - 5}
          textAnchor="end"
          fontSize="9.5"
          fill="var(--warning)"
          fontWeight="600"
        >
          Review threshold ({Math.round(reviewThreshold * 100)}%)
        </text>

        {/* Area & Curve */}
        <polygon points={areaPoints} fill="var(--tint)" fillOpacity={0.45} />
        <polyline
          fill="none"
          stroke="var(--accent)"
          strokeWidth="2.5"
          strokeLinejoin="round"
          strokeLinecap="round"
          points={polyPoints}
        />

        {/* Today point */}
        <circle
          cx={xFor(firstPt.day_offset)}
          cy={yFor(firstPt.recall)}
          r="4"
          fill="var(--accent)"
          stroke="var(--panel-solid)"
          strokeWidth="1.5"
        />

        {/* Review-due marker */}
        {hasDueMarker && (
          <g>
            <circle
              cx={xFor(dueDay as number)}
              cy={dueDay === 0 ? yFor(firstPt.recall) : threshY}
              r="4.5"
              fill="var(--warning)"
              stroke="var(--panel-solid)"
              strokeWidth="1.5"
            />
            <text
              x={Math.min(width - padR - 4, Math.max(padL + 34, xFor(dueDay as number)))}
              y={Math.max(padT + 12, (dueDay === 0 ? yFor(firstPt.recall) : threshY) - 10)}
              textAnchor="middle"
              fontSize="9.5"
              fill="var(--warning)"
              fontWeight="700"
            >
              {dueDay === 0 ? 'Due now' : `Due +${dueDay.toFixed(1)}d`}
            </text>
          </g>
        )}

        {/* Exam date marker */}
        <g>
          <line
            x1={examMarkerX}
            x2={examMarkerX}
            y1={padT}
            y2={padT + plotH}
            stroke="var(--green)"
            strokeWidth="1.5"
            strokeDasharray="3 3"
          />
          <circle
            cx={examMarkerX}
            cy={examMarkerY}
            r="4.5"
            fill="var(--green)"
            stroke="var(--panel-solid)"
            strokeWidth="1.5"
          />
          <text
            x={examMarkerX - 4}
            y={padT + 11}
            textAnchor="end"
            fontSize="9.5"
            fill="var(--green)"
            fontWeight="700"
          >
            Exam ({formatExamDateCopy(examDate)}): {Math.round(concept.p_exam * 100)}%
          </text>
        </g>
      </svg>
      <figcaption style={{ fontSize: 12, color: 'var(--muted)', marginTop: 6, textAlign: 'center' }}>
        Predicted recall if you do not practise
      </figcaption>
    </figure>
  );
}

export default function ConceptMapPanel({
  data,
  loading,
  error,
  onStartConcept,
}: ConceptMapPanelProps) {
  const [sortBy, setSortBy] = useState<SortKey>('recall_asc');
  const [selectedKey, setSelectedKey] = useState<string | null>(null);

  const groupedModules = useMemo(() => {
    if (!data?.concepts) return [];
    const sorted = [...data.concepts].sort((a, b) => {
      if (sortBy === 'recall_asc') return a.predicted_recall_now - b.predicted_recall_now;
      if (sortBy === 'weight_desc') return b.weight - a.weight;
      if (sortBy === 'due_asc') {
        const da = a.review_due_in_days ?? 999;
        const db = b.review_due_in_days ?? 999;
        return da - db;
      }
      return a.display_name.localeCompare(b.display_name);
    });

    const groups = new Map<string, ConceptViewItem[]>();
    for (const c of sorted) {
      const mod = c.module || 'General Syllabus';
      const arr = groups.get(mod) || [];
      arr.push(c);
      groups.set(mod, arr);
    }
    return Array.from(groups.entries()).sort((a, b) => a[0].localeCompare(b[0]));
  }, [data, sortBy]);

  const lowestRecallConcept = useMemo(() => {
    if (!data?.concepts?.length) return null;
    return [...data.concepts].sort((a, b) => a.predicted_recall_now - b.predicted_recall_now)[0];
  }, [data]);

  const selectedConcept = useMemo(() => {
    if (!data?.concepts?.length) return null;
    return (
      data.concepts.find((c) => c.concept_key === selectedKey) ||
      lowestRecallConcept ||
      data.concepts[0]
    );
  }, [data, selectedKey, lowestRecallConcept]);

  useEffect(() => {
    if (data?.concepts?.length && !data.concepts.some((c) => c.concept_key === selectedKey)) {
      setSelectedKey(lowestRecallConcept?.concept_key || data.concepts[0].concept_key);
    }
  }, [data, lowestRecallConcept, selectedKey]);

  return (
    <section className="adaptive-section" aria-labelledby="concept-map-heading">
      <div className="adaptive-section-header">
        <div>
          <span className="eyebrow" style={{ margin: 0 }}>CONCEPT MEMORY MAP</span>
          <h2 id="concept-map-heading" style={{ margin: '4px 0 4px', fontSize: 19 }}>
            Syllabus Concepts &amp; Forgetting Curves
          </h2>
          <p style={{ margin: 0, fontSize: 13, color: 'var(--muted)' }}>
            Select any concept to inspect its predicted recall trajectory without further practice.
          </p>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <label htmlFor="concept-sort" style={{ fontSize: 12, color: 'var(--muted)', fontWeight: 600 }}>
            Sort:
          </label>
          <select
            id="concept-sort"
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value as SortKey)}
            className="adaptive-select"
          >
            <option value="recall_asc">Lowest recall first</option>
            <option value="weight_desc">Highest exam weight</option>
            <option value="due_asc">Review due soonest</option>
            <option value="name_asc">Name (A–Z)</option>
          </select>
        </div>
      </div>

      {loading && !data ? (
        <div className="adaptive-card" aria-busy="true">
          <p style={{ margin: 0, color: 'var(--muted)', fontSize: 13 }}>Loading concept forgetting curves...</p>
        </div>
      ) : error ? (
        <div className="adaptive-card">
          <div className="explanation" style={{ borderColor: 'var(--danger)', background: 'var(--danger-subtle)' }}>
            <b style={{ color: 'var(--danger)' }}>Could not load concept map</b>
            <p>{error}</p>
          </div>
        </div>
      ) : !data || data.concepts.length === 0 ? (
        <div className="adaptive-card">
          <p style={{ margin: 0, color: 'var(--muted)', fontSize: 13 }}>
            No syllabus concepts found for this subject yet.
          </p>
        </div>
      ) : (
        <div className="concept-map-layout">
          <div className="concept-modules-col">
            {groupedModules.map(([modName, items]) => (
              <div key={modName} className="adaptive-card" style={{ padding: '16px 18px' }}>
                <h3 style={{ margin: '0 0 12px', fontSize: 14, color: 'var(--text)' }}>{modName}</h3>
                <div className="concept-tile-grid">
                  {items.map((c) => {
                    const status = getRecallStatus(c);
                    const selected = selectedConcept?.concept_key === c.concept_key;
                    const recallPct = Math.round(c.predicted_recall_now * 100);
                    return (
                      <button
                        key={c.concept_key}
                        type="button"
                        onClick={() => setSelectedKey(c.concept_key)}
                        aria-pressed={selected}
                        className={`concept-tile ${selected ? 'selected' : ''}`}
                      >
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6, width: '100%' }}>
                          <span style={{ fontSize: 11, fontWeight: 700, color: status.color }}>
                            {status.cue}
                          </span>
                          <span style={{ fontSize: 14, fontWeight: 800, color: status.color }}>
                            {recallPct}%
                          </span>
                        </div>
                        <div style={{ fontSize: 13, fontWeight: 600, textAlign: 'left', marginTop: 4, color: 'var(--text)' }}>
                          {c.display_name}
                        </div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', width: '100%', fontSize: 11, color: 'var(--muted)', marginTop: 6 }}>
                          <span>{c.weight > 0 ? `${c.weight.toFixed(1)}m` : 'No weight'}</span>
                          <span>{formatDueText(c.review_due_in_days)}</span>
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>

          {selectedConcept && (
            <aside className="adaptive-card concept-detail-panel" aria-label="Selected concept details">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 10, marginBottom: 10 }}>
                <div>
                  <span className="adaptive-pill muted">{selectedConcept.module || 'General'}</span>
                  <h3 style={{ margin: '8px 0 4px', fontSize: 18 }}>{selectedConcept.display_name}</h3>
                  <div style={{ fontSize: 12, color: 'var(--muted)' }}>
                    {selectedConcept.has_history
                      ? `${selectedConcept.evidence_count} logged answer${selectedConcept.evidence_count === 1 ? '' : 's'}`
                      : 'No practice history yet (using prior)'}
                    {selectedConcept.last_practiced_at
                      ? ` · Last practised ${new Date(selectedConcept.last_practiced_at).toLocaleDateString('en-GB', {
                          day: 'numeric',
                          month: 'short',
                          year: 'numeric',
                        })}`
                      : ''}
                  </div>
                </div>
                {onStartConcept && (
                  <button
                    type="button"
                    className="primary-btn"
                    onClick={() => onStartConcept(selectedConcept)}
                    style={{ padding: '7px 12px', fontSize: 12, display: 'inline-flex', alignItems: 'center', gap: 5, flexShrink: 0 }}
                  >
                    <Icon name="play" size={13} />
                    <span>Practice</span>
                  </button>
                )}
              </div>

              <div className="concept-stat-strip">
                <div>
                  <span>Recall now</span>
                  <b>{Math.round(selectedConcept.predicted_recall_now * 100)}%</b>
                </div>
                <div>
                  <span>Exam recall</span>
                  <b>{Math.round(selectedConcept.p_exam * 100)}%</b>
                </div>
                <div>
                  <span>Exam weight</span>
                  <b>{selectedConcept.weight > 0 ? `${selectedConcept.weight.toFixed(1)} marks` : '—'}</b>
                </div>
                <div>
                  <span>Review due</span>
                  <b>{formatDueText(selectedConcept.review_due_in_days)}</b>
                </div>
              </div>

              <div style={{ marginTop: 14 }}>
                <ForgettingCurveSvg
                  concept={selectedConcept}
                  horizonDays={data.horizon_days}
                  reviewThreshold={data.review_threshold}
                  examDate={data.exam_date}
                />
              </div>
            </aside>
          )}
        </div>
      )}
    </section>
  );
}
