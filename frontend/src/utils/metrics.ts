import type { ProgressOverview, SubjectProgressItem } from '../types';

export type SubjectTopicCounts = Pick<
  SubjectProgressItem,
  'topics_covered' | 'topics_studied' | 'topics_total' | 'topic_coverage'
>;

export type PracticeAccuracyInput = {
  correctAnswers?: number | null;
  questionsAttempted?: number | null;
  overview?: ProgressOverview | null;
  subjects?: SubjectProgressItem[];
};

/** Compute percentage of syllabus topics completed across the current semester's subjects. */
export function syllabusCovered(subjects: SubjectTopicCounts[]): number | null {
  if (!subjects || subjects.length === 0) return null;
  let completed = 0;
  let total = 0;
  for (const s of subjects) {
    if (typeof s.topics_total !== 'number' || s.topics_total <= 0) continue;
    const subjCompleted = Math.min(
      s.topics_total,
      Math.max(0, s.topics_covered ?? s.topics_studied ?? 0)
    );
    completed += subjCompleted;
    total += s.topics_total;
  }
  if (total <= 0) return null;
  return Math.round((completed / total) * 100);
}

/** Compute practice accuracy percentage from correct answers over questions attempted. */
export function practiceAccuracy(input: PracticeAccuracyInput): number | null {
  const { correctAnswers, questionsAttempted, overview, subjects } = input;
  if (
    typeof correctAnswers === 'number' &&
    typeof questionsAttempted === 'number' &&
    questionsAttempted > 0
  ) {
    return Math.round((correctAnswers / questionsAttempted) * 100);
  }
  if (
    overview?.average_quiz_percentage !== null &&
    overview?.average_quiz_percentage !== undefined
  ) {
    return Math.round(overview.average_quiz_percentage);
  }
  if (subjects && subjects.length > 0) {
    let weightedSum = 0;
    let totalQuizzes = 0;
    for (const s of subjects) {
      const qCount = s.quizzes_completed ?? 0;
      const score = s.average_quiz_percentage ?? s.practice_average_score;
      if (qCount > 0 && typeof score === 'number') {
        weightedSum += score * qCount;
        totalQuizzes += qCount;
      }
    }
    if (totalQuizzes > 0) {
      return Math.round(weightedSum / totalQuizzes);
    }
  }
  return null;
}

/** Return the consecutive days with recorded study activity. */
export function studyStreak(streakDays?: number | null): number {
  if (typeof streakDays !== 'number' || Number.isNaN(streakDays)) return 0;
  return Math.max(0, Math.round(streakDays));
}
