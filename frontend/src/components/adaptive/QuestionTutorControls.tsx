import { useState } from 'react';
import { Icon } from '../Icons';
import { api, ApiHttpError, IS_MOCK_API } from '../../services/api';
import { isNotFoundError, markHintFeatureOff } from '../../services/adaptiveFeatures';
import type { HintCitation, HintResponse } from '../../types';

export const CONFIDENCE_OPTIONS: ReadonlyArray<{ value: number; label: string }> = [
  { value: 1, label: '1 · Guessing' },
  { value: 2, label: '2 · Unsure' },
  { value: 3, label: '3 · Moderate' },
  { value: 4, label: '4 · Fairly sure' },
  { value: 5, label: '5 · Very sure' },
];

export function getDefaultMaxHintLevel(source: 'quiz' | 'exam_practice' | 'daily_task'): number {
  return source === 'daily_task' ? 3 : 4;
}

export function canRequestNextHint(
  maxLevelReached: number,
  maxLevelAllowed: number
): boolean {
  return maxLevelReached < maxLevelAllowed;
}

function formatCitation(c: HintCitation): string {
  const parts: string[] = [];
  if (c.document_title) parts.push(c.document_title);
  else if (c.subject_code) parts.push(c.subject_code);
  if (c.module) parts.push(c.module);
  if (c.page !== null && c.page !== undefined) parts.push(`p. ${c.page}`);
  else if (c.slide !== null && c.slide !== undefined) parts.push(`slide ${c.slide}`);
  return parts.join(' · ') || 'Course Notes';
}

function levelTitle(level: number): string {
  if (level === 1) return 'Level 1 · Nudge';
  if (level === 2) return 'Level 2 · Principle';
  if (level === 3) return 'Level 3 · Partial Step';
  return 'Level 4 · Full Solution';
}

export interface QuestionTutorControlsProps {
  questionId: string;
  source: 'quiz' | 'exam_practice' | 'daily_task';
  subjectId?: string | null;
  concept?: string | null;
  showHintButton: boolean;
  showConfidenceInput: boolean;
  confidence?: number;
  onConfidenceChange: (value: number | undefined) => void;
  maxHintLevelUsed: number;
  onMaxHintLevelChange: (level: number) => void;
  disabled?: boolean;
}

export default function QuestionTutorControls({
  questionId,
  source,
  subjectId,
  concept,
  showHintButton,
  showConfidenceInput,
  confidence,
  onConfidenceChange,
  maxHintLevelUsed,
  onMaxHintLevelChange,
  disabled = false,
}: QuestionTutorControlsProps) {
  const [hints, setHints] = useState<HintResponse[]>([]);
  const [maxAllowed, setMaxAllowed] = useState<number>(() => getDefaultMaxHintLevel(source));
  const [loadingHint, setLoadingHint] = useState(false);
  const [hintNotice, setHintNotice] = useState<string | null>(null);
  const [mockUngrounded, setMockUngrounded] = useState(false);

  if (!showHintButton && !showConfidenceInput) {
    return null;
  }

  const nextLevel = Math.min(maxAllowed, maxHintLevelUsed + 1);
  const atCap = !canRequestNextHint(maxHintLevelUsed, maxAllowed);

  async function handleRequestHint() {
    if (loadingHint || atCap || disabled) return;
    setLoadingHint(true);
    setHintNotice(null);
    try {
      const res = await api.tutor.hint({
        subject_id: subjectId || undefined,
        question_ref: { source, id: questionId },
        concept: concept || undefined,
        level: nextLevel,
      });
      if (res.max_level_allowed) {
        setMaxAllowed(res.max_level_allowed);
      }
      setHints((prev) => [...prev, res]);
      if (res.grounded) {
        onMaxHintLevelChange(Math.max(maxHintLevelUsed, res.max_level_reached || res.level));
      }
    } catch (err: any) {
      if (isNotFoundError(err)) {
        const msg = (err?.message || '').toLowerCase();
        if (msg.includes('not enabled')) {
          markHintFeatureOff();
          return;
        }
        setHintNotice('Hint reference could not be resolved for this question.');
      } else if (err instanceof ApiHttpError && err.status === 429) {
        setHintNotice('You have reached the hint rate limit for this question. Please review the hints above and try answering.');
      } else {
        setHintNotice(err?.message || 'Unable to fetch a hint right now.');
      }
    } finally {
      setLoadingHint(false);
    }
  }

  async function handleMockGroundedToggle(grounded: boolean) {
    if (!IS_MOCK_API) return;
    const m = await import('../../mocks/adaptiveFixtures');
    m.setMockHintGroundedMode(grounded);
    setMockUngrounded(!grounded);
  }

  return (
    <div className="tutor-controls-wrap">
      {showHintButton && (
        <div className="tutor-hint-section">
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <button
                type="button"
                className="outline-btn"
                disabled={disabled || loadingHint || atCap}
                onClick={handleRequestHint}
                data-testid="hint-request-btn"
                style={{ padding: '7px 12px', fontSize: 12, display: 'inline-flex', alignItems: 'center', gap: 6 }}
              >
                <Icon name="lightbulb" size={14} style={{ color: 'var(--warning)' }} />
                <span>
                  {loadingHint
                    ? 'Finding grounded hint...'
                    : atCap
                    ? `Max hint level reached (${maxAllowed}/${maxAllowed})`
                    : `Hint (Level ${nextLevel} of ${maxAllowed})`}
                </span>
              </button>
              {maxHintLevelUsed > 0 && (
                <span className="adaptive-pill muted" data-testid="hint-level-used-badge">
                  Hints used: Level {maxHintLevelUsed}
                </span>
              )}
            </div>

            {IS_MOCK_API && (
              <button
                type="button"
                className="adaptive-chip-btn"
                onClick={() => handleMockGroundedToggle(mockUngrounded)}
                title="Toggle synthetic grounded vs ungrounded hint response"
              >
                Mock hint: {mockUngrounded ? 'Ungrounded' : 'Grounded'}
              </button>
            )}
          </div>

          {hintNotice && (
            <div className="tutor-notice-box" role="status">
              {hintNotice}
            </div>
          )}

          {hints.length > 0 && (
            <div className="tutor-hints-list" aria-live="polite">
              {hints.map((h, i) => (
                <div
                  key={`${questionId}-hint-${i}`}
                  className={`tutor-hint-card ${
                    !h.grounded ? 'ungrounded' : h.level === 4 ? 'full-solution' : ''
                  }`}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, marginBottom: 4, flexWrap: 'wrap' }}>
                    <strong style={{ fontSize: 12 }}>
                      {!h.grounded ? 'Not grounded in notes' : levelTitle(h.level)}
                    </strong>
                    {h.grounded && h.level === 4 && (
                      <span className="adaptive-pill warning">Full solution</span>
                    )}
                  </div>
                  <p style={{ margin: 0, fontSize: 13, lineHeight: 1.5, whiteSpace: 'pre-line' }}>
                    {h.hint}
                  </p>
                  {h.grounded && h.citations.length > 0 && (
                    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 8 }}>
                      {h.citations.map((cit, cIdx) => (
                        <span key={cIdx} className="adaptive-pill muted" style={{ fontSize: 11 }}>
                          📄 {formatCitation(cit)}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {showConfidenceInput && (
        <div className="confidence-section">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6, gap: 8, flexWrap: 'wrap' }}>
            <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--muted)' }}>
              Confidence (optional, skippable)
            </span>
            {confidence !== undefined && (
              <button
                type="button"
                style={{ fontSize: 11, color: 'var(--muted)', textDecoration: 'underline' }}
                onClick={() => onConfidenceChange(undefined)}
              >
                Skip
              </button>
            )}
          </div>
          <div className="confidence-pill-row" role="group" aria-label="Confidence rating 1 to 5">
            {CONFIDENCE_OPTIONS.map((opt) => {
              const active = confidence === opt.value;
              return (
                <button
                  key={opt.value}
                  type="button"
                  disabled={disabled}
                  aria-pressed={active}
                  onClick={() => onConfidenceChange(active ? undefined : opt.value)}
                  className={`confidence-pill ${active ? 'active' : ''}`}
                >
                  {opt.label}
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
