export interface ExamPracticeTargetingNoticeProps {
  conceptName?: string | null;
  conceptTargeting?: 'targeted' | 'fallback_module' | 'off';
  isConceptTargetedEnabled: boolean;
  hasConceptId: boolean;
}

export default function ExamPracticeTargetingNotice({
  conceptName,
  conceptTargeting,
  isConceptTargetedEnabled,
  hasConceptId,
}: ExamPracticeTargetingNoticeProps) {
  const showPractising =
    Boolean(conceptName) &&
    (conceptTargeting === 'targeted' || (isConceptTargetedEnabled && hasConceptId && conceptTargeting !== 'fallback_module'));

  const showFallback = conceptTargeting === 'fallback_module';

  if (!showPractising && !showFallback) {
    return null;
  }

  return (
    <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', marginTop: 8 }}>
      {showPractising && (
        <span className="adaptive-pill accent" data-testid="practising-concept-badge">
          Practising: {conceptName}
        </span>
      )}
      {showFallback && (
        <span className="adaptive-pill muted" role="status" data-testid="concept-fallback-note">
          Not enough notes found for this concept, practising the module instead
        </span>
      )}
    </div>
  );
}
