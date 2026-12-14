import { ApiHttpError } from '../services/api';

export const EXAM_PRACTICE_QUALITY_ERROR_MESSAGE =
  "Couldn't generate good questions for this topic, try again or choose another topic";

export interface ModuleNotesUnavailableInfo {
  module?: string;
  subjectCode?: string;
  message: string;
}

/**
 * Extracts structured MODULE_NOTES_UNAVAILABLE info from HTTP 422 responses
 * returned by POST /exam-practice/generate.
 */
export function isModuleNotesUnavailableError(err: unknown): ModuleNotesUnavailableInfo | null {
  if (!(err instanceof ApiHttpError) || err.status !== 422) {
    return null;
  }
  const detail = err.detail;
  if (detail && typeof detail === 'object') {
    const rec = detail as Record<string, unknown>;
    if (rec.code === 'MODULE_NOTES_UNAVAILABLE') {
      return {
        module: typeof rec.module === 'string' ? rec.module : undefined,
        subjectCode: typeof rec.subject_code === 'string' ? rec.subject_code : undefined,
        message:
          typeof rec.message === 'string' && rec.message.trim()
            ? rec.message
            : 'No notes have been loaded for this module yet.',
      };
    }
  }
  return null;
}

/**
 * Formats errors returned by POST /exam-practice/generate so that quality-gate
 * rejections (422) and upstream/mock fallback failures (502) render a clear,
 * student-friendly message instead of raw backend/HTTP error details.
 */
export function formatExamPracticeGenerateError(err: unknown): string {
  const noNotes = isModuleNotesUnavailableError(err);
  if (noNotes) {
    return noNotes.message;
  }
  if (err instanceof ApiHttpError && (err.status === 422 || err.status === 502)) {
    return EXAM_PRACTICE_QUALITY_ERROR_MESSAGE;
  }
  if (err instanceof Error && err.message.trim()) {
    return err.message;
  }
  return 'Failed to generate exam practice session.';
}
