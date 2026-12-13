import type { DashboardSummaryResponse, ProgressOverview, SubjectProgressItem } from '../types';

export function isDevDemoMode(): boolean {
  if (!import.meta.env.DEV || typeof window === 'undefined') return false;
  return new URLSearchParams(window.location.search).get('demo') === '1';
}

export function isDevDemoEmptyState(): boolean {
  if (!import.meta.env.DEV || typeof window === 'undefined') return false;
  return new URLSearchParams(window.location.search).get('empty') === '1';
}

export type DemoWeakTopic = {
  id: string;
  topic: string;
  subject_code: string;
  mastery: number;
  to: string;
};

export type DailyActivityPoint = {
  label: string;
  dayName: string;
  count: number;
  isToday: boolean;
};

export type DevDemoData = {
  summary: DashboardSummaryResponse;
  overview: ProgressOverview;
  subjects: SubjectProgressItem[];
  examCountdown: { days: number; label: string } | null;
  examDatesBySubjectId: Record<string, string>;
  weakTopics: DemoWeakTopic[];
  dailyActivity: DailyActivityPoint[];
  nextTopicBySubjectId: Record<string, string>;
};

function isoDaysFromToday(days: number): string {
  const d = new Date();
  d.setHours(0, 0, 0, 0);
  d.setDate(d.getDate() + days);
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

export function getDevDemoData(): DevDemoData {
  const empty = isDevDemoEmptyState();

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
      weak_topic_count: 2,
      mastery_percentage: 70,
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
      quizzes_completed: 3,
      average_quiz_percentage: 68,
      weak_topic_count: 1,
      mastery_percentage: 67,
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
      weak_topic_count: 1,
      mastery_percentage: 67,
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
      mastery_percentage: 77,
    },
  ];

  const overview: ProgressOverview = {
    subjects_active: 4,
    topics_studied: 84,
    grounded_activities: 42,
    tasks_completed: 14,
    tasks_generated: 18,
    quizzes_completed: 12,
    exam_practices_completed: 3,
    pyqs_completed: 9,
    average_quiz_percentage: 71,
    weak_topics_count: empty ? 0 : 4,
    recommendations: empty ? [] : ['Review Constraint Satisfaction Problems in CST401'],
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

  const weakTopics: DemoWeakTopic[] = empty
    ? []
    : [
        {
          id: 'wt-1',
          topic: 'Arc Consistency & Backtracking',
          subject_code: 'CST401',
          mastery: 28,
          to: '/practice?topic=Arc%20Consistency%20%26%20Backtracking',
        },
        {
          id: 'wt-2',
          topic: 'HAZOP Study & Risk Matrix',
          subject_code: 'MCN401',
          mastery: 36,
          to: '/practice?topic=HAZOP%20Study%20%26%20Risk%20Matrix',
        },
        {
          id: 'wt-3',
          topic: 'Alpha-Beta Pruning',
          subject_code: 'CST401',
          mastery: 44,
          to: '/practice?topic=Alpha-Beta%20Pruning',
        },
        {
          id: 'wt-4',
          topic: 'EIA Screening & Scoping',
          subject_code: 'CET415',
          mastery: 52,
          to: '/practice?topic=EIA%20Screening%20%26%20Scoping',
        },
      ];

  const dayInitials = ['S', 'M', 'T', 'W', 'T', 'F', 'S'];
  const dayNames = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
  const sampleCounts = [3, 0, 5, 4, 2, 6, 4];
  const today = new Date();
  const dailyActivity: DailyActivityPoint[] = empty
    ? []
    : sampleCounts.map((count, idx) => {
        const d = new Date(today);
        d.setDate(today.getDate() - (6 - idx));
        const dow = d.getDay();
        return {
          label: dayInitials[dow],
          dayName: dayNames[dow],
          count,
          isToday: idx === 6,
        };
      });

  const examDatesBySubjectId: Record<string, string> = empty
    ? {}
    : {
        'demo-cst401': isoDaysFromToday(12),
        'demo-csl411': isoDaysFromToday(30),
      };

  const nextTopicBySubjectId: Record<string, string> = {
    'demo-cst401': 'Constraint Satisfaction Problems',
    'demo-mcn401': 'Hazard Identification & Control',
    'demo-cet415': 'Environmental Management Plan',
    'demo-csl411': 'Intermediate Code Generation',
  };

  return {
    summary,
    overview,
    subjects,
    examCountdown: empty ? null : { days: 12, label: 'CST401 exam' },
    examDatesBySubjectId,
    weakTopics,
    dailyActivity,
    nextTopicBySubjectId,
  };
}
