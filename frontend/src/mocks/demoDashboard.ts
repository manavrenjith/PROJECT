import type { DashboardSummaryResponse, ProgressOverview, SubjectProgressItem } from '../types';

export function isDevDemoMode(): boolean {
  if (!import.meta.env.DEV || typeof window === 'undefined') return false;
  return new URLSearchParams(window.location.search).get('demo') === '1';
}

export type DevDemoData = {
  summary: DashboardSummaryResponse;
  overview: ProgressOverview;
  subjects: SubjectProgressItem[];
  examCountdown: { days: number; label: string };
};

export function getDevDemoData(): DevDemoData {
  const subjects: SubjectProgressItem[] = [
    {
      subject_id: 'demo-cst401',
      subject_code: 'CST401',
      subject_name: 'Artificial Intelligence',
      semester: 'S7',
      branch: 'CSE',
      status: 'ACTIVE',
      topics_studied: 21,
      topics_covered: 21,
      topics_total: 30,
      grounded_activity_count: 14,
      tasks_completed: 5,
      quizzes_completed: 4,
      average_quiz_percentage: 74,
      weak_topic_count: 1,
    },
    {
      subject_id: 'demo-mcn401',
      subject_code: 'MCN401',
      subject_name: 'Industrial Safety Engineering',
      semester: 'S7',
      branch: 'CSE',
      status: 'ACTIVE',
      topics_studied: 20,
      topics_covered: 20,
      topics_total: 30,
      grounded_activity_count: 9,
      tasks_completed: 3,
      quizzes_completed: 2,
      average_quiz_percentage: 68,
      weak_topic_count: 1,
    },
    {
      subject_id: 'demo-cet415',
      subject_code: 'CET415',
      subject_name: 'Environmental Impact Assessment',
      semester: 'S7',
      branch: 'CSE',
      status: 'ACTIVE',
      topics_studied: 20,
      topics_covered: 20,
      topics_total: 30,
      grounded_activity_count: 8,
      tasks_completed: 2,
      quizzes_completed: 2,
      average_quiz_percentage: 70,
      weak_topic_count: 0,
    },
    {
      subject_id: 'demo-csl411',
      subject_code: 'CSL411',
      subject_name: 'Compiler Lab',
      semester: 'S7',
      branch: 'CSE',
      status: 'ACTIVE',
      topics_studied: 23,
      topics_covered: 23,
      topics_total: 30,
      grounded_activity_count: 11,
      tasks_completed: 4,
      quizzes_completed: 3,
      average_quiz_percentage: 72,
      weak_topic_count: 0,
    },
  ];

  const overview: ProgressOverview = {
    subjects_active: 4,
    topics_studied: 84,
    grounded_activities: 42,
    tasks_completed: 14,
    tasks_generated: 18,
    quizzes_completed: 11,
    average_quiz_percentage: 71,
    weak_topics_count: 2,
    recommendations: ['Review Constraint Satisfaction Problems in CST401'],
    overall_mastery_percentage: 71,
  };

  const summary: DashboardSummaryResponse = {
    active_semester: 'S7',
    branch: 'CSE',
    overview,
    active_subjects: subjects,
    today_task: null,
    recent_activity: [
      {
        id: 'demo-act-1',
        activity_type: 'CHAT_QUERY',
        source: 'AI Assistant',
        subject_code: 'CST401',
        subject_name: 'Artificial Intelligence',
        module: 'Module 3',
        topic: 'Constraint Satisfaction Problems',
        created_at: new Date().toISOString(),
      },
    ],
    total_points: 420,
    current_streak: 6,
  };

  return {
    summary,
    overview,
    subjects,
    examCountdown: { days: 12, label: 'CST401 exam' },
  };
}
