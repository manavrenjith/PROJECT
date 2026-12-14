import { ApiHttpError } from '../services/api';

export const EXAM_PRACTICE_QUALITY_ERROR_MESSAGE =
  "Couldn't generate good questions for this topic, try again or choose another topic";

/**
 * Formats errors returned by POST /exam-practice/generate so that quality-gate
 * rejections (422) and upstream/mock fallback failures (502) render a clear,
 * student-friendly message instead of raw backend/HTTP error details.
 */
export function formatExamPracticeGenerateError(err: unknown): string {
  if (err instanceof ApiHttpError && (err.status === 422 || err.status === 502)) {
    return EXAM_PRACTICE_QUALITY_ERROR_MESSAGE;
  }
  if (err instanceof Error && err.message.trim()) {
    return err.message;
  }
  return 'Failed to generate exam practice session.';
}
