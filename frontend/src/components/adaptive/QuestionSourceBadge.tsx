import React from 'react';

type QuestionSourceBadgeProps = {
  questionSource?: 'bank' | 'generated' | null;
  sessionSource?: 'bank' | 'mixed' | 'generated' | null;
};

/**
 * Neutral marker displayed only on bank-served reviewed questions.
 * Hidden when question_source is absent/generated or feature flag is off.
 */
export default function QuestionSourceBadge({
  questionSource,
  sessionSource,
}: QuestionSourceBadgeProps) {
  const isBankServed = questionSource === 'bank' || (!questionSource && sessionSource === 'bank');
  if (!isBankServed) {
    return null;
  }

  return (
    <span className="quiz-source-badge reviewed-bank" data-testid="reviewed-question-badge">
      Reviewed question
    </span>
  );
}
