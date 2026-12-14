import type {
  AcademicDocument,
  AcademicSubject,
  BadgeItem,
  ChatMessage,
  ChatSession,
  DashboardSummaryResponse,
  ExamPractice,
  ExamPracticeResult,
  LeaderboardResponse,
  NotificationListResponse,
  ProgressOverview,
  SubjectDetail,
  SubjectProgressItem,
  User,
} from '../types';

export function getDevDemoScenario(): 'new' | 'prepared' | null {
  if (!import.meta.env.DEV || typeof window === 'undefined') return null;
  const val = new URLSearchParams(window.location.search).get('scenario');
  if (val === 'new' || val === 'prepared') return val;
  return null;
}

export function getDevDemoUser(): User {
  const isNew = getDevDemoScenario() === 'new' || isDevDemoEmptyState();
  return {
    id: 'u-1',
    username: 'Aarav',
    email: 'aarav@ktu.edu.in',
    role: 'student',
    active_semester: 'S3',
    branch: 'CSE',
    total_points: isNew ? 0 : 420,
    current_streak: isNew ? 0 : 6,
    is_active: true,
    created_at: '2026-01-15T00:00:00Z',
  };
}

export function getDevDemoNotifications(): NotificationListResponse {
  const now = Date.now();
  return {
    items: [
      {
        id: 'n-1',
        title: 'Weak topic flagged: AVL Tree Rotations',
        message: 'Accuracy dropped to 42% in your latest CST201 practice.',
        type: 'weak_topic',
        is_read: false,
        created_at: new Date(now - 1800 * 1000).toISOString(),
        link: '/practice',
      },
      {
        id: 'n-2',
        title: '6-day study streak reached',
        message: 'Keep practicing today to maintain your S3 CSE streak.',
        type: 'streak',
        is_read: false,
        created_at: new Date(now - 3600 * 1000 * 5).toISOString(),
        link: '/progress',
      },
      {
        id: 'n-3',
        title: 'CST201 May 2024 paper indexed',
        message: 'New previous year questions are available in PYQs.',
        type: 'system',
        is_read: true,
        created_at: new Date(now - 86400 * 1000).toISOString(),
        link: '/pyqs',
      },
    ],
    unread_count: 2,
    total: 3,
  };
}

export function isDevDemoMode(): boolean {
  if (!import.meta.env.DEV || typeof window === 'undefined') return false;
  return new URLSearchParams(window.location.search).get('demo') === '1';
}

export function isDevDemoEmptyState(): boolean {
  if (!import.meta.env.DEV || typeof window === 'undefined') return false;
  return new URLSearchParams(window.location.search).get('empty') === '1';
}

export function isDevDemoLoadingState(): boolean {
  if (!import.meta.env.DEV || typeof window === 'undefined') return false;
  return new URLSearchParams(window.location.search).get('loading') === '1';
}

export function isDevDemoErrorState(): boolean {
  if (!import.meta.env.DEV || typeof window === 'undefined') return false;
  return new URLSearchParams(window.location.search).get('error') === '1';
}

export function getDevDemoChatParam(): string | null {
  if (!import.meta.env.DEV || typeof window === 'undefined') return null;
  return new URLSearchParams(window.location.search).get('chat');
}

export function getDevDemoSessionParam(): string | null {
  if (!import.meta.env.DEV || typeof window === 'undefined') return null;
  return new URLSearchParams(window.location.search).get('session');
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
  const empty = isDevDemoEmptyState() || getDevDemoScenario() === 'new';

  const subjects: SubjectProgressItem[] = empty ? [] : [
    {
      subject_id: 'demo-cst201',
      subject_code: 'CST201',
      subject_name: 'Data Structures',
      semester: 'S3',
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
      subject_id: 'demo-cst203',
      subject_code: 'CST203',
      subject_name: 'Logic System Design',
      semester: 'S3',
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
      subject_id: 'demo-cst205',
      subject_code: 'CST205',
      subject_name: 'Object Oriented Programming',
      semester: 'S3',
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
      subject_id: 'demo-csl201',
      subject_code: 'CSL201',
      subject_name: 'Data Structures Lab',
      semester: 'S3',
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

  const overview: ProgressOverview = empty
    ? {
        subjects_active: 0,
        topics_studied: 0,
        grounded_activities: 0,
        tasks_completed: 0,
        tasks_generated: 0,
        quizzes_completed: 0,
        exam_practices_completed: 0,
        pyqs_completed: 0,
        average_quiz_percentage: undefined as unknown as number,
        weak_topics_count: 0,
        recommendations: [],
        overall_mastery_percentage: 0,
      }
    : {
        subjects_active: 4,
        topics_studied: 84,
        grounded_activities: 42,
        tasks_completed: 14,
        tasks_generated: 18,
        quizzes_completed: 12,
        exam_practices_completed: 3,
        pyqs_completed: 9,
        average_quiz_percentage: 71,
        weak_topics_count: 4,
        recommendations: ['Review AVL Tree Rotations in CST201'],
        overall_mastery_percentage: 71,
      };

  const summary: DashboardSummaryResponse = {
    active_semester: 'S3',
    branch: 'CSE',
    overview,
    active_subjects: subjects,
    today_task: null,
    recent_activity: empty
      ? []
      : [
          {
            id: 'demo-act-1',
            activity_type: 'CHAT_QUERY',
            source: 'AI Assistant',
            subject_code: 'CST201',
            subject_name: 'Data Structures',
            module: 'Module 3',
            topic: 'AVL Tree Rotations',
            created_at: new Date().toISOString(),
          },
        ],
    total_points: empty ? 0 : 420,
    current_streak: empty ? 0 : 6,
  };

  const weakTopics: DemoWeakTopic[] = empty
    ? []
    : [
      {
        id: 'wt-1',
        topic: 'AVL Tree Rotations',
        subject_code: 'CST201',
        mastery: 28,
        to: '/practice?topic=AVL%20Tree%20Rotations',
      },
      {
        id: 'wt-2',
        topic: 'Karnaugh Map Minimization',
        subject_code: 'CST203',
        mastery: 36,
        to: '/practice?topic=Karnaugh%20Map%20Minimization',
      },
      {
        id: 'wt-3',
        topic: 'Dijkstra Shortest Path',
        subject_code: 'CST201',
        mastery: 44,
        to: '/practice?topic=Dijkstra%20Shortest%20Path',
      },
      {
        id: 'wt-4',
        topic: 'Polymorphism & Interfaces',
        subject_code: 'CST205',
        mastery: 52,
        to: '/practice?topic=Polymorphism%20%26%20Interfaces',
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
      'demo-cst201': isoDaysFromToday(12),
      'demo-csl201': isoDaysFromToday(30),
    };

  const nextTopicBySubjectId: Record<string, string> = {
    'demo-cst201': 'AVL Tree Rotations',
    'demo-cst203': 'Karnaugh Map Minimization',
    'demo-cst205': 'Polymorphism & Interfaces',
    'demo-csl201': 'Binary Search Tree Lab',
  };

  return {
    summary,
    overview,
    subjects,
    examCountdown: empty ? null : { days: 12, label: 'CST201 exam' },
    examDatesBySubjectId,
    weakTopics,
    dailyActivity,
    nextTopicBySubjectId,
  };
}

export function getDevDemoChatData(mode?: string | null): {
  sessions: ChatSession[];
  messages: ChatMessage[];
} {
  const now = new Date().toISOString();
  const sessions: ChatSession[] = [
    {
      id: 'demo-chat-1',
      user_id: 'demo-user',
      title: 'Arc consistency with an example',
      created_at: now,
      updated_at: now,
    },
    {
      id: 'demo-chat-2',
      user_id: 'demo-user',
      title: 'Alpha-Beta Pruning cutoff',
      created_at: now,
      updated_at: now,
    },
  ];
  if (mode === 'streaming') {
    return {
      sessions,
      messages: [
        {
          id: 'demo-m1',
          role: 'user',
          content: 'Explain arc consistency with an example',
          createdAt: now,
        },
        {
          id: 'demo-m2-stream',
          role: 'assistant',
          content: '',
          isGenerating: true,
          createdAt: now,
        },
      ],
    };
  }
  if (mode === 'partial') {
    return {
      sessions,
      messages: [
        {
          id: 'demo-m1',
          role: 'user',
          content: 'Explain arc consistency with an example',
          createdAt: now,
        },
        {
          id: 'demo-m2-partial',
          role: 'assistant',
          content:
            'Arc consistency ensures every value in a variable\'s domain has at least one valid partner in each connected variable\'s domain.\n\n### AC-3 Steps\n1. Initialize a queue with all directed arcs in the constraint graph.',
          isGenerating: true,
          createdAt: now,
        },
      ],
    };
  }
  const messages: ChatMessage[] = [
    {
      id: 'demo-m1',
      role: 'user',
      content: 'Explain arc consistency with an example',
      createdAt: now,
    },
    {
      id: 'demo-m2',
      role: 'assistant',
      content:
        '### Arc Consistency (AC-3)\n\nArc consistency ensures every value in a variable\'s domain has at least one valid partner in each connected variable\'s domain. In a binary CSP with domain size `d` (where `|D_i| <= d`), `AC-3` reduces the search space via `revise(csp, xi, xj)` before backtracking begins.\n\n1. Initialize a queue with all directed arcs `(X_i, X_j)` from the constraint graph.\n2. Pop an arc `(X_i, X_j)` and remove values in `D_i` that have no consistent support in `D_j`.\n3. If any value is removed from `D_i`, re-enqueue all incoming neighbor arcs `(X_k, X_i)`.\n\nFor example, if `X` in `{1, 2, 3}`, `Y` in `{2, 4}`, and `Y = 2 * X`, then `X = 3` is pruned, leaving `D_X = {1, 2}`.\n\n```python\ndef ac3(csp):\n    # AC-3 enforces binary arc consistency across every directed constraint pair (Xi, Xj) in O(e * d^3) worst-case time.\n    queue = list(csp.arcs)\n    while queue:\n        xi, xj = queue.pop(0)\n        if revise(csp, xi, xj):\n            if not csp.domains[xi]:\n                return False\n            for xk in csp.neighbors[xi]:\n                if xk != xj:\n                    queue.append((xk, xi))\n    return True\n```',
      sources: [
        { title: 'CST401 Module 3 Notes', module: 'Module 3', page: 14 },
        { title: 'KTU May 2024 Question Paper', module: 'Module 3', page: 3 },
      ],
      createdAt: now,
    },
    {
      id: 'demo-m3',
      role: 'user',
      content: 'When does AC-3 fail?',
      createdAt: now,
    },
    {
      id: 'demo-m4',
      role: 'assistant',
      content:
        'AC-3 fails and returns False as soon as any variable domain becomes empty during revision, which proves the CSP has no valid solution.',
      createdAt: now,
    },
  ];
  return { sessions, messages };
}

export function getDevDemoPracticeData(mode: string | null): {
  examPractice: ExamPractice;
  examResult: ExamPracticeResult | null;
} {
  const questions = [
    {
      id: 'demo-q1',
      question_order: 1,
      question_type: 'MCQ' as const,
      question_text:
        'Which heuristic selects the variable with the fewest legal values remaining in its domain?',
      options: [
        'Degree heuristic',
        'Minimum Remaining Values (MRV)',
        'Least Constraining Value',
        'Hill Climbing',
      ],
      possible_points: 4,
      source_type: 'PYQ' as const,
      exam_year: 2024,
      module: 'Module 3',
      topic: 'Constraint Satisfaction Problems',
    },
    {
      id: 'demo-q2',
      question_order: 2,
      question_type: 'SHORT_ANSWER' as const,
      question_text:
        'Explain why arc consistency alone cannot solve all constraint satisfaction problems.',
      possible_points: 6,
      source_type: 'SYLLABUS' as const,
      module: 'Module 3',
      topic: 'Arc Consistency',
    },
    {
      id: 'demo-q3',
      question_order: 3,
      question_type: 'SHORT_ANSWER' as const,
      question_text:
        'If a binary CSP has n = 4 variables and domain size d = 3, what is the maximum number of directed arcs?',
      possible_points: 4,
      source_type: 'SYLLABUS' as const,
      module: 'Module 3',
      topic: 'AC-3 Complexity',
    },
  ];

  const now = new Date().toISOString();
  const examPractice: ExamPractice = {
    id: 'demo-practice-1',
    title: 'CST401 · Constraint Satisfaction Problems',
    description: 'Practice questions from KTU syllabus and previous papers.',
    subject_id: 'demo-cst401',
    subject_code: 'CST401',
    module: 'Module 3',
    topic: 'Constraint Satisfaction Problems',
    quiz_type: 'SUBJECT_PRACTICE',
    mode: 'SUBJECT_PRACTICE',
    status: 'PENDING',
    question_count: questions.length,
    estimated_minutes: 15,
    created_at: now,
    questions: questions.map((q) => ({
      ...q,
      difficulty: 'MEDIUM',
    })),
  };

  if (mode === 'correct' || mode === 'incorrect' || mode === 'results') {
    const allResults = [
      {
        question_id: 'demo-q1',
        question_order: 1,
        question_type: 'MCQ' as const,
        question_text: questions[0].question_text,
        student_answer: 'Minimum Remaining Values (MRV)',
        correct_answer: 'Minimum Remaining Values (MRV)',
        is_correct: true,
        score: 1,
        earned_points: 4,
        possible_points: 4,
        feedback: 'Correct! MRV fails fast by choosing the most constrained variable.',
        explanation: 'MRV picks the variable with the smallest remaining domain.',
        source_type: 'PYQ' as const,
      },
      {
        question_id: 'demo-q2',
        question_order: 2,
        question_type: 'SHORT_ANSWER' as const,
        question_text: questions[1].question_text,
        student_answer: 'It only checks pairs of variables.',
        correct_answer:
          'Arc consistency enforces only 2-consistency (binary pairs) and may miss global cycles.',
        is_correct: false,
        score: 0,
        earned_points: 0,
        possible_points: 6,
        feedback: 'Incomplete: mention 2-consistency and multi-variable cycles.',
        explanation: 'Higher-order cycles can remain inconsistent even when every arc is consistent.',
        source_type: 'SYLLABUS' as const,
        source_document: 'KTU May 2024 Question Paper',
      },
    ];

    const filteredResults =
      mode === 'correct'
        ? [allResults[0]]
        : mode === 'incorrect'
          ? [allResults[1]]
          : allResults;

    const examResult: ExamPracticeResult = {
      attempt_id: 'demo-attempt-1',
      practice_id: 'demo-practice-1',
      score: mode === 'incorrect' ? 0 : 1,
      total_questions: filteredResults.length,
      correct_answers: mode === 'incorrect' ? 0 : 1,
      percentage: mode === 'correct' ? 100 : mode === 'incorrect' ? 0 : 50,
      earned_points: mode === 'incorrect' ? 0 : 4,
      new_streak: 6,
      weak_topics: mode === 'correct' ? [] : ['Arc Consistency'],
      message: 'Session evaluated on the server.',
      results: filteredResults,
    };
    return { examPractice, examResult };
  }

  return { examPractice, examResult: null };
}

export function getDevDemoBadgesData(): {
  badges: BadgeItem[];
  total_unlocked: number;
} {
  const now = new Date().toISOString();
  const badges: BadgeItem[] = [
    { id: 'b1', name: 'Consistent Learner', description: 'Study 5 days in a row', category: 'STREAK', rarity: 'COMMON', icon: 'flame', bonus_points: 50, unlocked: true, unlocked_at: now, progress_pct: 100 },
    { id: 'b2', name: 'Syllabus Explorer', description: 'Study 10 topics', category: 'CURRICULUM', rarity: 'COMMON', icon: 'compass', bonus_points: 40, unlocked: true, unlocked_at: now, progress_pct: 100 },
    { id: 'b3', name: 'Practice Starter', description: 'Complete 10 quizzes', category: 'CURRICULUM', rarity: 'RARE', icon: 'target', bonus_points: 50, unlocked: true, unlocked_at: now, progress_pct: 100 },
    { id: 'b4', name: 'Subject Master', description: 'Reach 80% in a subject', category: 'MASTERY', rarity: 'EPIC', icon: 'award', bonus_points: 100, unlocked: false, progress_pct: 70 },
    { id: 'b5', name: 'Paper Solver', description: 'Complete 10 PYQ papers', category: 'CURRICULUM', rarity: 'RARE', icon: 'file', bonus_points: 75, unlocked: false, progress_pct: 90 },
    { id: 'b6', name: 'Fortnight Focus', description: 'Study 14 days in a row', category: 'STREAK', rarity: 'EPIC', icon: 'flame', bonus_points: 120, unlocked: false, progress_pct: 42 },
  ];
  return { badges, total_unlocked: 3 };
}

export function getDevDemoLeaderboardData(): LeaderboardResponse {
  const entries = [
    { rank: 1, user_id: 'u2', username: 'Diya', display_name: 'Diya', semester: 'S7', branch: 'CSE', total_points: 540, current_streak: 9, quizzes_completed: 16, accuracy_pct: 84, is_current_user: false },
    { rank: 2, user_id: 'u-1', username: 'Aarav', display_name: 'Aarav', semester: 'S7', branch: 'CSE', total_points: 420, current_streak: 6, quizzes_completed: 12, accuracy_pct: 71, is_current_user: true },
    { rank: 3, user_id: 'u3', username: 'Rohan', display_name: 'Rohan', semester: 'S7', branch: 'CSE', total_points: 380, current_streak: 4, quizzes_completed: 10, accuracy_pct: 68, is_current_user: false },
    { rank: 4, user_id: 'u4', username: 'Meera', display_name: 'Meera', semester: 'S7', branch: 'CSE', total_points: 310, current_streak: 3, quizzes_completed: 8, accuracy_pct: 65, is_current_user: false },
  ];
  return {
    semester: 'S7',
    branch: 'CSE',
    cohort_size: 24,
    top_entries: entries,
    current_user_entry: entries[1],
  };
}

export function getDevDemoSubjectDetail(): {
  subject: AcademicSubject & { modules: Array<{ module: string; topics: string[] }> };
  detail: SubjectDetail;
  documents: AcademicDocument[];
} {
  const now = new Date().toISOString();
  const subject = {
    id: 'demo-cst401',
    code: 'CST401',
    name: 'Artificial Intelligence',
    semester: 'S7',
    branch: 'CSE',
    document_count: 2,
    created_at: now,
    updated_at: now,
    modules: [
      { module: 'Module 1: Introduction & Intelligent Agents', topics: ['PEAS description', 'Agent architectures'] },
      { module: 'Module 2: Problem Solving & Search', topics: ['BFS & DFS', 'A* heuristic search'] },
      { module: 'Module 3: Constraint Satisfaction & Games', topics: ['Arc consistency', 'Alpha-beta pruning'] },
    ],
  };
  const detail: SubjectDetail = {
    subject: {
      id: 'demo-cst401',
      code: 'CST401',
      name: 'Artificial Intelligence',
      semester: 'S7',
      branch: 'CSE',
    },
    statistics: {
      topics_studied: 21,
      grounded_activities: 14,
      tasks_completed: 5,
      quizzes_completed: 4,
      average_quiz_percentage: 74,
      weak_topic_count: 1,
    },
    topics: [],
    weak_topics: [],
    recent_activities: [],
  };
  const documents: AcademicDocument[] = [
    {
      id: 'doc-1',
      subject_id: 'demo-cst401',
      title: 'CST401 Module 3 Lecture Notes',
      document_type: 'notes',
      file_name: 'cst401_mod3.pdf',
      file_url: '#',
      chunk_count: 42,
      processing_status: 'READY',
      created_at: now,
      updated_at: now,
    },
    {
      id: 'doc-2',
      subject_id: 'demo-cst401',
      title: 'CST401 May 2024 Question Paper',
      document_type: 'pyq',
      file_name: 'cst401_may2024.pdf',
      file_url: '#',
      chunk_count: 18,
      processing_status: 'READY',
      created_at: now,
      updated_at: now,
    },
  ];
  return { subject, detail, documents };
}

export function getDevDemoUnitTopics(
  _subjectId: string,
  unitNumber: string
): Array<{
  topic: string;
  module?: string;
  activity_count: number;
  quiz_count: number;
  average_quiz_percentage: number | null;
  needs_review: boolean;
  last_activity_at?: string | null;
}> {
  const mod = `Module ${unitNumber}`;
  const now = new Date().toISOString();
  if (unitNumber === '1') {
    return [
      { topic: 'Intelligent Agents and Environments', module: mod, activity_count: 3, quiz_count: 2, average_quiz_percentage: 85, needs_review: false, last_activity_at: now },
      { topic: 'Uninformed Search: BFS, DFS, and Iterative Deepening', module: mod, activity_count: 2, quiz_count: 1, average_quiz_percentage: 78, needs_review: false, last_activity_at: now },
      { topic: 'Heuristic Search: A* and Admissibility', module: mod, activity_count: 0, quiz_count: 0, average_quiz_percentage: null, needs_review: false, last_activity_at: null },
    ];
  }
  return [
    { topic: 'Constraint Satisfaction Problems (CSP) Formulation', module: mod, activity_count: 4, quiz_count: 2, average_quiz_percentage: 82, needs_review: false, last_activity_at: now },
    { topic: 'Arc Consistency (AC-3 Algorithm)', module: mod, activity_count: 2, quiz_count: 1, average_quiz_percentage: 68, needs_review: true, last_activity_at: now },
    { topic: 'Backtracking Search with MRV and Forward Checking', module: mod, activity_count: 0, quiz_count: 0, average_quiz_percentage: null, needs_review: false, last_activity_at: null },
  ];
}

