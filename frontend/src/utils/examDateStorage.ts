export type ExamDateReadResult = {
  date: string | null;
  storageOk: boolean;
};

export type ExamDateWriteResult = {
  storageOk: boolean;
  error?: string;
};

const KEY_PREFIX = 'padam_exam_date_';

function isValidIsoDate(val: string | null): val is string {
  return Boolean(val && /^\d{4}-\d{2}-\d{2}$/.test(val));
}

export function formatExamDateCopy(isoDate: string): string {
  if (!isValidIsoDate(isoDate)) return isoDate;
  const parsed = new Date(`${isoDate}T00:00:00`);
  if (Number.isNaN(parsed.getTime())) return isoDate;
  return parsed.toLocaleDateString('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  });
}

export function readStoredExamDate(subjectId: string): ExamDateReadResult {
  if (!subjectId) return { date: null, storageOk: true };
  try {
    if (typeof window === 'undefined' || !window.localStorage) {
      return { date: null, storageOk: false };
    }
    const raw = window.localStorage.getItem(`${KEY_PREFIX}${subjectId}`);
    return {
      date: isValidIsoDate(raw) ? raw : null,
      storageOk: true,
    };
  } catch {
    return { date: null, storageOk: false };
  }
}

export function writeStoredExamDate(subjectId: string, examDate: string | null): ExamDateWriteResult {
  if (!subjectId) return { storageOk: true };
  try {
    if (typeof window === 'undefined' || !window.localStorage) {
      return { storageOk: false, error: 'Browser storage is unavailable.' };
    }
    const key = `${KEY_PREFIX}${subjectId}`;
    if (examDate && isValidIsoDate(examDate)) {
      window.localStorage.setItem(key, examDate);
    } else {
      window.localStorage.removeItem(key);
    }
    return { storageOk: true };
  } catch (err: any) {
    return {
      storageOk: false,
      error: err?.message || 'Unable to save exam date in browser storage.',
    };
  }
}
