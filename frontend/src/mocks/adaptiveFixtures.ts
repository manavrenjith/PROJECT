import type {
  AcademicSubject,
  AdaptiveConceptsResponse,
  AdaptiveFeaturesResponse,
  AdaptivePlanV2Response,
  DailyTask,
  DailyTaskVerificationQuizResponse,
  DailyTaskVerificationResult,
  ExamPractice,
  ExamPracticeAvailability,
  ExamPracticeGenerateRequest,
  ExamPracticeResult,
  HintRequestPayload,
  HintResponse,
  MasterySummaryResponse,
  Quiz,
  QuizSubmitResult,
  User,
} from '../types';

export type MockScenarioId = 'ok' | 'insufficient_evidence' | 'no_weights' | 'fallback';

const MOCK_SUBJECT_ID = 'demo-subj-cst401';
const MOCK_SUBJECT_CODE = 'CST401';
const MOCK_SUBJECT_NAME = 'Artificial Intelligence (Synthetic Demo)';

let currentScenario: MockScenarioId = 'ok';
let mockHintGroundedMode = true;
const mockHintLevelByKey = new Map<string, number>();

export function getMockScenario(): MockScenarioId {
  return currentScenario;
}

export function setMockScenario(scenario: MockScenarioId): void {
  currentScenario = scenario;
}

export function getMockHintGroundedMode(): boolean {
  return mockHintGroundedMode;
}

export function setMockHintGroundedMode(grounded: boolean): void {
  mockHintGroundedMode = grounded;
}

export function getMockUser(): User {
  return {
    id: 'demo-user-0001',
    username: 'demo_student_mock',
    email: 'demo_student@demo.padam.invalid',
    role: 'student',
    branch: 'CSE',
    active_semester: 'S7',
    total_points: 245,
    current_streak: 5,
    is_active: true,
    created_at: '2026-11-01T09:00:00Z',
  };
}

export function getMockSubjects(): { items: AcademicSubject[]; total: number } {
  return {
    items: [
      {
        id: MOCK_SUBJECT_ID,
        code: MOCK_SUBJECT_CODE,
        name: MOCK_SUBJECT_NAME,
        branch: 'CSE',
        semester: 'S7',
        description: 'Synthetic mock subject for offline UI demo.',
        document_count: 3,
        created_at: '2026-11-01T09:00:00Z',
        updated_at: '2026-11-01T09:00:00Z',
      },
    ],
    total: 1,
  };
}

function buildCurve(startRecall: number, halfDropDays: number, horizon: number) {
  const pts = [];
  for (let d = 0; d <= horizon; d++) {
    const r = Math.max(0.22, 0.2 + (startRecall - 0.2) / Math.sqrt(1 + 0.234568 * (d / Math.max(0.5, halfDropDays))));
    pts.push({ day_offset: d, recall: Number(r.toFixed(4)) });
  }
  return pts;
}

export function getMockMasterySummary(
  subjectId: string,
  examDate?: string | null
): MasterySummaryResponse {
  const assumed = !examDate;
  const effDate = examDate || '2026-12-27';
  const scenario = currentScenario;

  if (scenario === 'insufficient_evidence') {
    return {
      subject_id: subjectId || MOCK_SUBJECT_ID,
      subject_code: MOCK_SUBJECT_CODE,
      subject_name: MOCK_SUBJECT_NAME,
      exam_date: effDate,
      assumed_exam_date: assumed,
      reliability: 'insufficient_evidence',
      weights_confidence: 'high',
      student_events_count: 8,
      min_events_required: 20,
      projected_score: null,
      available_marks: null,
      projected_share: null,
      per_module: [],
      uncertainty_note:
        'Only 8 answer events recorded in this subject (minimum 20 required for a reliable projected exam score). Keep practicing to unlock your projection.',
      streak: {
        current_streak: 2,
        freezes_available: 0,
        freezes_earned: 0,
        freezes_used: 0,
        total_review_days: 2,
      },
      mastered_concepts_count: 0,
      mastery_xp_total: 24,
      mastery_xp_today: 8,
      daily_xp_cap: 100,
      recent_badges: [],
      calibration: null,
      rated_answers_count: 8,
      calibration_min_rated: 20,
    };
  }

  if (scenario === 'no_weights') {
    return {
      subject_id: subjectId || MOCK_SUBJECT_ID,
      subject_code: MOCK_SUBJECT_CODE,
      subject_name: MOCK_SUBJECT_NAME,
      exam_date: effDate,
      assumed_exam_date: assumed,
      reliability: 'no_weights',
      weights_confidence: 'none',
      student_events_count: 24,
      min_events_required: 20,
      projected_score: null,
      available_marks: null,
      projected_share: null,
      per_module: [],
      uncertainty_note:
        'No reviewed PYQ concept weights are available for this subject yet, so a weighted projected exam score cannot be computed.',
      streak: {
        current_streak: 4,
        freezes_available: 0,
        freezes_earned: 0,
        freezes_used: 0,
        total_review_days: 4,
      },
      mastered_concepts_count: 1,
      mastery_xp_total: 68,
      mastery_xp_today: 16,
      daily_xp_cap: 100,
      recent_badges: [],
      calibration: {
        score: 0.84,
        rated_count: 22,
        window_size: 20,
        is_calibrated: true,
      },
      rated_answers_count: 22,
      calibration_min_rated: 20,
    };
  }

  return {
    subject_id: subjectId || MOCK_SUBJECT_ID,
    subject_code: MOCK_SUBJECT_CODE,
    subject_name: MOCK_SUBJECT_NAME,
    exam_date: effDate,
    assumed_exam_date: assumed,
    reliability: 'ok',
    weights_confidence: 'high',
    student_events_count: 34,
    min_events_required: 20,
    projected_score: 68.4,
    available_marks: 100.0,
    projected_share: 0.684,
    per_module: [
      { module: 'Module 1', projected_marks: 17.6, available_marks: 22.0, share: 0.8, concept_count: 2 },
      { module: 'Module 2', projected_marks: 21.8, available_marks: 34.0, share: 0.6412, concept_count: 2 },
      { module: 'Module 3', projected_marks: 29.0, available_marks: 44.0, share: 0.6591, concept_count: 2 },
    ],
    uncertainty_note:
      'Synthetic mock projection across 6 concepts weighted by 4 simulated past papers (34 logged answers).',
    streak: {
      current_streak: 8,
      freezes_available: 1,
      freezes_earned: 1,
      freezes_used: 0,
      total_review_days: 8,
    },
    mastered_concepts_count: 2,
    mastery_xp_total: 184,
    mastery_xp_today: 42,
    daily_xp_cap: 100,
    recent_badges: [
      {
        id: 'CONCEPT_MASTERED',
        name: 'Concept Mastered',
        description: 'Reached m >= 0.90 and predicted recall >= 0.80 with at least 5 logged answers.',
        rarity: 'RARE',
        unlocked_at: '2026-12-05T14:20:00Z',
      },
      {
        id: 'CALIBRATED',
        name: 'Well Calibrated',
        description: 'Achieved strong confidence calibration over your last 20 rated answers.',
        rarity: 'RARE',
        unlocked_at: '2026-12-04T11:10:00Z',
      },
    ],
    calibration: {
      score: 0.875,
      rated_count: 24,
      window_size: 20,
      is_calibrated: true,
    },
    rated_answers_count: 24,
    calibration_min_rated: 20,
  };
}

export function getMockAdaptivePlan(
  subjectId: string,
  minutes = 45,
  examDate?: string | null
): AdaptivePlanV2Response {
  const assumed = !examDate;
  const effDate = examDate || '2026-12-27';
  const scenario = currentScenario;

  if (scenario === 'fallback' || scenario === 'insufficient_evidence' || scenario === 'no_weights') {
    const reliability =
      scenario === 'no_weights'
        ? 'no_weights'
        : scenario === 'insufficient_evidence'
        ? 'insufficient_evidence'
        : 'ok';
    return {
      subject_id: subjectId || MOCK_SUBJECT_ID,
      subject_code: MOCK_SUBJECT_CODE,
      subject_name: MOCK_SUBJECT_NAME,
      minutes_budget: minutes,
      minutes_used: 30,
      total_expected_marks_gained: 0,
      exam_date: effDate,
      assumed_exam_date: assumed,
      weights_confidence: scenario === 'no_weights' ? 'none' : 'high',
      weights_papers_count: scenario === 'no_weights' ? 0 : 3,
      weights_tagged_items_count: scenario === 'no_weights' ? 0 : 12,
      student_events_count: scenario === 'insufficient_evidence' ? 8 : 24,
      reliability,
      fallback_used: true,
      arm: 'control',
      policy_name: 'fallback',
      parameters_version: 'm1_default_v1+p5e_eb_v1',
      reason: 'Using standard adaptive recommendations until enough evidence and weights are present.',
      items: [
        {
          concept_id: 'demo-c-2',
          concept_key: `${MOCK_SUBJECT_ID}:alpha beta pruning`,
          display_name: 'Alpha Beta Pruning',
          module: 'Module 2',
          activity_name: 'REVIEW',
          minutes: 15,
          expected_marks_gained: 0,
          p_exam_before: null,
          p_exam_after: null,
          predicted_recall_now: null,
          days_since_last_practice: null,
          weight: 0,
          evidence_count: 2,
          weight_papers_count: 0,
          weight_items_count: 0,
          reason: 'Recommended from recent quiz mistakes (standard recommender).',
        },
        {
          concept_id: 'demo-c-4',
          concept_key: `${MOCK_SUBJECT_ID}:bayesian networks`,
          display_name: 'Bayesian Networks',
          module: 'Module 3',
          activity_name: 'QUIZ',
          minutes: 15,
          expected_marks_gained: 0,
          p_exam_before: null,
          p_exam_after: null,
          predicted_recall_now: null,
          days_since_last_practice: null,
          weight: 0,
          evidence_count: 1,
          weight_papers_count: 0,
          weight_items_count: 0,
          reason: 'Core Module 3 syllabus topic not practiced recently.',
        },
      ],
    };
  }

  const allItems = [
    {
      concept_id: 'demo-c-2',
      concept_key: `${MOCK_SUBJECT_ID}:alpha beta pruning`,
      display_name: 'Alpha Beta Pruning',
      module: 'Module 2',
      activity_name: 'QUIZ_4',
      minutes: 8,
      expected_marks_gained: 2.84,
      p_exam_before: 0.44,
      p_exam_after: 0.62,
      predicted_recall_now: 0.56,
      days_since_last_practice: 7.2,
      weight: 18.0,
      evidence_count: 5,
      weight_papers_count: 4,
      weight_items_count: 6,
      reason:
        'Alpha Beta Pruning was last practiced 7.2 days ago with 56% recall now (5 events; weight 18.0 marks from 4 papers/6 items); an 8-minute quiz 4 lifts exam recall from 44% to 62% (+2.84 expected marks).',
    },
    {
      concept_id: 'demo-c-5',
      concept_key: `${MOCK_SUBJECT_ID}:bayesian networks`,
      display_name: 'Bayesian Networks',
      module: 'Module 3',
      activity_name: 'QUIZ_3',
      minutes: 6,
      expected_marks_gained: 2.15,
      p_exam_before: 0.38,
      p_exam_after: 0.52,
      predicted_recall_now: 0.42,
      days_since_last_practice: 11.4,
      weight: 22.0,
      evidence_count: 3,
      weight_papers_count: 4,
      weight_items_count: 7,
      reason:
        'Bayesian Networks was last practiced 11.4 days ago with 42% recall now (3 events; weight 22.0 marks from 4 papers/7 items); a 6-minute quiz 3 lifts exam recall from 38% to 52% (+2.15 expected marks).',
    },
    {
      concept_id: 'demo-c-6',
      concept_key: `${MOCK_SUBJECT_ID}:propositional resolution`,
      display_name: 'Propositional Resolution',
      module: 'Module 3',
      activity_name: 'QUICK_REVIEW_2',
      minutes: 4,
      expected_marks_gained: 1.48,
      p_exam_before: 0.51,
      p_exam_after: 0.64,
      predicted_recall_now: 0.72,
      days_since_last_practice: 3.5,
      weight: 22.0,
      evidence_count: 6,
      weight_papers_count: 4,
      weight_items_count: 6,
      reason:
        'Propositional Resolution was last practiced 3.5 days ago with 72% recall now (6 events; weight 22.0 marks from 4 papers/6 items); a 4-minute quick review 2 lifts exam recall from 51% to 64% (+1.48 expected marks).',
    },
    {
      concept_id: 'demo-c-3',
      concept_key: `${MOCK_SUBJECT_ID}:constraint satisfaction`,
      display_name: 'Constraint Satisfaction',
      module: 'Module 2',
      activity_name: 'QUIZ_4',
      minutes: 8,
      expected_marks_gained: 1.12,
      p_exam_before: 0.375,
      p_exam_after: 0.53,
      predicted_recall_now: 0.375,
      days_since_last_practice: null,
      weight: 16.0,
      evidence_count: 0,
      weight_papers_count: 3,
      weight_items_count: 4,
      reason:
        'Constraint Satisfaction has no prior practice (weight 16.0 marks from 3 papers/4 items); an 8-minute quiz 4 lifts predicted exam recall from 38% to 53% (+1.12 expected marks).',
    },
  ];

  const items = minutes <= 20 ? allItems.slice(0, 2) : minutes >= 90 ? allItems : allItems.slice(0, 3);
  const used = items.reduce((acc, it) => acc + it.minutes, 0);
  const gain = items.reduce((acc, it) => acc + it.expected_marks_gained, 0);

  return {
    subject_id: subjectId || MOCK_SUBJECT_ID,
    subject_code: MOCK_SUBJECT_CODE,
    subject_name: MOCK_SUBJECT_NAME,
    minutes_budget: minutes,
    minutes_used: used,
    total_expected_marks_gained: Number(gain.toFixed(2)),
    exam_date: effDate,
    assumed_exam_date: assumed,
    weights_confidence: 'high',
    weights_papers_count: 4,
    weights_tagged_items_count: 28,
    student_events_count: 34,
    reliability: 'ok',
    fallback_used: false,
    arm: 'treatment',
    policy_name: 'scheduler',
    parameters_version: 'm1_default_v1+p5e_eb_v1',
    reason: null,
    items,
  };
}

export function getMockAdaptiveConcepts(
  subjectId: string,
  examDate?: string | null
): AdaptiveConceptsResponse {
  const assumed = !examDate;
  const effDate = examDate || '2026-12-27';
  const horizon = 21;
  return {
    subject_id: subjectId || MOCK_SUBJECT_ID,
    subject_code: MOCK_SUBJECT_CODE,
    subject_name: MOCK_SUBJECT_NAME,
    exam_date: effDate,
    assumed_exam_date: assumed,
    horizon_days: horizon,
    review_threshold: 0.8,
    reliability: currentScenario === 'no_weights' ? 'no_weights' : currentScenario === 'insufficient_evidence' ? 'insufficient_evidence' : 'ok',
    weights_confidence: currentScenario === 'no_weights' ? 'none' : 'high',
    weights_papers_count: currentScenario === 'no_weights' ? 0 : 4,
    weights_tagged_items_count: currentScenario === 'no_weights' ? 0 : 28,
    student_events_count: currentScenario === 'insufficient_evidence' ? 8 : 34,
    concepts: [
      {
        concept_id: 'demo-c-1',
        concept_key: `${MOCK_SUBJECT_ID}:a star search`,
        display_name: 'A Star Search',
        module: 'Module 1',
        weight: 12.0,
        evidence_count: 9,
        last_practiced_at: '2026-12-05T15:00:00Z',
        predicted_recall_now: 0.89,
        p_exam: 0.81,
        has_history: true,
        forgetting_curve: buildCurve(0.89, 28, horizon),
        review_due_in_days: 9.4,
      },
      {
        concept_id: 'demo-c-4',
        concept_key: `${MOCK_SUBJECT_ID}:heuristic admissibility`,
        display_name: 'Heuristic Admissibility',
        module: 'Module 1',
        weight: 10.0,
        evidence_count: 6,
        last_practiced_at: '2026-12-04T10:00:00Z',
        predicted_recall_now: 0.84,
        p_exam: 0.72,
        has_history: true,
        forgetting_curve: buildCurve(0.84, 15, horizon),
        review_due_in_days: 3.1,
      },
      {
        concept_id: 'demo-c-2',
        concept_key: `${MOCK_SUBJECT_ID}:alpha beta pruning`,
        display_name: 'Alpha Beta Pruning',
        module: 'Module 2',
        weight: 18.0,
        evidence_count: 5,
        last_practiced_at: '2026-11-29T12:00:00Z',
        predicted_recall_now: 0.56,
        p_exam: 0.44,
        has_history: true,
        forgetting_curve: buildCurve(0.56, 7, horizon),
        review_due_in_days: 0,
      },
      {
        concept_id: 'demo-c-3',
        concept_key: `${MOCK_SUBJECT_ID}:constraint satisfaction`,
        display_name: 'Constraint Satisfaction',
        module: 'Module 2',
        weight: 16.0,
        evidence_count: 0,
        last_practiced_at: null,
        predicted_recall_now: 0.375,
        p_exam: 0.375,
        has_history: false,
        forgetting_curve: Array.from({ length: horizon + 1 }, (_, d) => ({
          day_offset: d,
          recall: 0.375,
        })),
        review_due_in_days: 0,
      },
      {
        concept_id: 'demo-c-5',
        concept_key: `${MOCK_SUBJECT_ID}:bayesian networks`,
        display_name: 'Bayesian Networks',
        module: 'Module 3',
        weight: 22.0,
        evidence_count: 3,
        last_practiced_at: '2026-11-25T09:00:00Z',
        predicted_recall_now: 0.42,
        p_exam: 0.38,
        has_history: true,
        forgetting_curve: buildCurve(0.42, 5, horizon),
        review_due_in_days: 0,
      },
      {
        concept_id: 'demo-c-6',
        concept_key: `${MOCK_SUBJECT_ID}:propositional resolution`,
        display_name: 'Propositional Resolution',
        module: 'Module 3',
        weight: 22.0,
        evidence_count: 6,
        last_practiced_at: '2026-12-03T16:00:00Z',
        predicted_recall_now: 0.72,
        p_exam: 0.51,
        has_history: true,
        forgetting_curve: buildCurve(0.72, 10, horizon),
        review_due_in_days: 0,
      },
    ],
  };
}

export function getMockHint(payload: HintRequestPayload): HintResponse {
  const ref = payload.question_ref;
  const maxAllowed = ref?.source === 'daily_task' ? 3 : 4;
  if (payload.level > maxAllowed) {
    throw new Error(
      `Requested hint level ${payload.level} exceeds maximum allowed level ${maxAllowed} for ${ref?.source}.`
    );
  }
  const key = ref ? `${ref.source}:${ref.id}` : payload.question_id || 'free-text';
  const prevMax = mockHintLevelByKey.get(key) || 0;

  if (!mockHintGroundedMode) {
    return {
      level: payload.level,
      hint: 'I could not find sufficient supporting course notes for this question, so I cannot provide a grounded hint.',
      citations: [],
      grounded: false,
      reason: 'top_score_0.3100_below_threshold_0.5000',
      max_level_reached: prevMax,
      max_level_allowed: maxAllowed,
      leakage_checked: false,
      fallback_used: false,
    };
  }

  const nextMax = Math.max(prevMax, payload.level);
  mockHintLevelByKey.set(key, nextMax);

  const hintsByLevel: Record<number, string> = {
    1: 'This question tests how informed heuristic search combines path cost with a goal estimate.',
    2: 'In your Module 1 notes (p. 14), A* search evaluates each node using total estimated cost from start through n to the goal, and remains optimal when the heuristic never overestimates.',
    3: 'Step 1: Identify g(n) as the exact cost incurred from the start node to n, and h(n) as the estimated remaining cost. Combine these two terms before picking the next frontier node.',
    4: 'Full Solution: A* minimizes f(n) = g(n) + h(n), balancing the actual path cost g(n) with an admissible heuristic estimate h(n).\n\nAnswer: B) f(n) = g(n) + h(n)',
  };

  return {
    level: payload.level,
    hint: hintsByLevel[payload.level] || hintsByLevel[1],
    citations: [
      {
        document_id: 'demo-doc-1',
        document_title: 'CST401 AI Lecture Notes (Synthetic)',
        subject_code: MOCK_SUBJECT_CODE,
        module: 'Module 1',
        page: 14,
        slide: null,
        chunk_id: 'demo-doc-1_3',
        chunk_index: 3,
        score: 0.89,
      },
    ],
    grounded: true,
    reason: null,
    max_level_reached: nextMax,
    max_level_allowed: maxAllowed,
    leakage_checked: Boolean(ref) && payload.level < 4,
    fallback_used: false,
  };
}

export function getMockAdaptiveFeatures(): AdaptiveFeaturesResponse {
  return {
    adaptive_plan: true,
    mastery_gamification: true,
    hint_tutor: true,
    concept_targeted_practice: true,
  };
}

export function getMockExamPractice(req?: ExamPracticeGenerateRequest): ExamPractice {
  const targetedConceptId = req?.concept_id || null;
  let conceptTargeting: 'targeted' | 'fallback_module' | 'off' = 'off';
  let activeTopic = 'A Star Search';
  let activeModule = req?.module || 'Module 1';

  if (targetedConceptId) {
    if (targetedConceptId === 'demo-c-fallback') {
      conceptTargeting = 'fallback_module';
    } else {
      conceptTargeting = 'targeted';
      const names: Record<string, { topic: string; mod: string }> = {
        'demo-c-astar': { topic: 'A Star Search', mod: 'Module 1' },
        'demo-c-heur': { topic: 'Heuristic Admissibility', mod: 'Module 1' },
        'demo-c-ab': { topic: 'Alpha Beta Pruning', mod: 'Module 2' },
        'demo-c-csp': { topic: 'Constraint Satisfaction', mod: 'Module 2' },
        'demo-c-res': { topic: 'Propositional Resolution', mod: 'Module 3' },
        'demo-c-bn': { topic: 'Bayesian Networks', mod: 'Module 3' },
      };
      const match = names[targetedConceptId];
      if (match) {
        activeTopic = match.topic;
        activeModule = match.mod;
      }
    }
  }

  return {
    id: 'demo-ep-1',
    title: `CST401 ${activeModule} Synthetic Practice`,
    description: 'Offline mock practice session for UI demonstration.',
    subject_id: MOCK_SUBJECT_ID,
    subject_code: MOCK_SUBJECT_CODE,
    module: activeModule,
    topic: activeTopic,
    quiz_type: 'EXAM_PRACTICE',
    mode: req?.mode || 'MODULE_PRACTICE',
    status: 'PENDING',
    question_count: 2,
    estimated_minutes: 6,
    created_at: '2026-12-06T10:00:00Z',
    concept_targeting: conceptTargeting,
    question_source: targetedConceptId ? 'mixed' : undefined,
    questions: [
      {
        id: 'demo-q-1',
        question_order: 1,
        question_type: 'MCQ',
        question_text: 'Which evaluation function does A* search minimize when selecting the next node?',
        options: [
          'A) g(n) only',
          'B) f(n) = g(n) + h(n)',
          'C) h(n) only',
          'D) g(n) - h(n)',
        ],
        subject_code: MOCK_SUBJECT_CODE,
        module: 'Module 1',
        topic: 'A Star Search',
        source_type: 'AI_GENERATED',
        question_source: targetedConceptId ? 'bank' : undefined,
        possible_points: 4,
      },
      {
        id: 'demo-q-2',
        question_order: 2,
        question_type: 'MCQ',
        question_text: 'When is a heuristic h(n) considered admissible in A* search?',
        options: [
          'A) It always equals 0',
          'B) It never overestimates the true minimum cost to the goal',
          'C) It exceeds the true cost by at least 1',
          'D) It ignores edge weights',
        ],
        subject_code: MOCK_SUBJECT_CODE,
        module: 'Module 1',
        topic: 'Heuristic Admissibility',
        source_type: 'PYQ',
        exam_year: 2024,
        question_source: targetedConceptId ? 'generated' : undefined,
        possible_points: 4,
      },
    ],
  };
}

export function getMockExamAvailability(subjectId: string): ExamPracticeAvailability {
  return {
    subject_id: subjectId || MOCK_SUBJECT_ID,
    subject_code: MOCK_SUBJECT_CODE,
    subject_name: MOCK_SUBJECT_NAME,
    semester: 'S7',
    branch: 'CSE',
    modules: ['Module 1', 'Module 2', 'Module 3'],
    has_notes: true,
    has_pyqs: true,
    available_years: [2024, 2023],
  };
}

export function getMockExamSubmitResult(answers: Array<{ question_id: string; answer: string }>): ExamPracticeResult {
  const q1Ans = answers.find((a) => a.question_id === 'demo-q-1')?.answer || '';
  const q2Ans = answers.find((a) => a.question_id === 'demo-q-2')?.answer || '';
  const c1 = q1Ans.includes('f(n) = g(n) + h(n)');
  const c2 = q2Ans.includes('never overestimates');
  const score = (c1 ? 1 : 0) + (c2 ? 1 : 0);
  return {
    attempt_id: 'demo-att-1',
    practice_id: 'demo-ep-1',
    score,
    total_questions: 2,
    correct_answers: score,
    percentage: (score / 2) * 100,
    weak_topics: score < 2 ? ['A Star Search'] : [],
    message: 'Synthetic mock grading complete.',
    earned_points: score * 12,
    streak_bonus: 0,
    new_streak: 5,
    updated_total_points: 245 + score * 12,
    newly_unlocked_badges: [],
    results: [
      {
        question_id: 'demo-q-1',
        question_order: 1,
        question_type: 'MCQ',
        question_text: 'Which evaluation function does A* search minimize when selecting the next node?',
        student_answer: q1Ans,
        correct_answer: 'B) f(n) = g(n) + h(n)',
        is_correct: c1,
        score: c1 ? 1 : 0,
        explanation: 'A* combines actual path cost g(n) and admissible heuristic estimate h(n).',
        source_type: 'AI_GENERATED',
        module: 'Module 1',
        topic: 'A Star Search',
        possible_points: 4,
        earned_points: c1 ? 4 : 0,
      },
      {
        question_id: 'demo-q-2',
        question_order: 2,
        question_type: 'MCQ',
        question_text: 'When is a heuristic h(n) considered admissible in A* search?',
        student_answer: q2Ans,
        correct_answer: 'B) It never overestimates the true minimum cost to the goal',
        is_correct: c2,
        score: c2 ? 1 : 0,
        explanation: 'Admissibility requires h(n) <= h*(n) for every node n.',
        source_type: 'PYQ',
        exam_year: 2024,
        module: 'Module 1',
        topic: 'Heuristic Admissibility',
        possible_points: 4,
        earned_points: c2 ? 4 : 0,
      },
    ],
  };
}

export function getMockTodayQuiz(): Quiz {
  return {
    id: 'demo-quiz-1',
    title: 'CST401 Daily Knowledge Check (Synthetic)',
    description: 'Offline mock knowledge check.',
    subject_code: MOCK_SUBJECT_CODE,
    subject_name: MOCK_SUBJECT_NAME,
    module: 'Module 2',
    topic: 'Alpha Beta Pruning',
    status: 'PENDING',
    question_count: 1,
    estimated_minutes: 5,
    created_at: '2026-12-06T09:00:00Z',
    questions: [
      {
        id: 'demo-kc-q1',
        question_order: 1,
        question_type: 'MCQ',
        question_text: 'What does alpha represent in alpha-beta pruning?',
        options: [
          'A) Minimum score the maximizing player is assured of',
          'B) Maximum depth of the game tree',
          'C) Total leaf nodes pruned',
          'D) Branching factor squared',
        ],
        module: 'Module 2',
        topic: 'Alpha Beta Pruning',
        possible_points: 4,
      },
    ],
  };
}

export function getMockQuizSubmitResult(answers: Array<{ question_id: string; answer: string }>): QuizSubmitResult {
  const ans = answers[0]?.answer || '';
  const ok = ans.includes('maximizing player');
  return {
    attempt_id: 'demo-kc-att-1',
    quiz_id: 'demo-quiz-1',
    score: ok ? 1 : 0,
    total_questions: 1,
    correct_answers: ok ? 1 : 0,
    percentage: ok ? 100 : 0,
    weak_topics: ok ? [] : ['Alpha Beta Pruning'],
    message: 'Synthetic mock quiz evaluation complete.',
    earned_points: ok ? 20 : 0,
    streak_bonus: 0,
    new_streak: 5,
    updated_total_points: 245 + (ok ? 20 : 0),
    newly_unlocked_badges: [],
    results: [
      {
        question_id: 'demo-kc-q1',
        question_order: 1,
        question_type: 'MCQ',
        question_text: 'What does alpha represent in alpha-beta pruning?',
        student_answer: ans,
        correct_answer: 'A) Minimum score the maximizing player is assured of',
        is_correct: ok,
        score: ok ? 1 : 0,
        explanation: 'Alpha tracks the best (highest) guaranteed value along the path to MAX.',
        possible_points: 4,
        earned_points: ok ? 4 : 0,
      },
    ],
  };
}

export function getMockDailyTask(): DailyTask {
  return {
    id: 'demo-task-1',
    user_id: 'demo-user-0001',
    title: 'Review Alpha Beta Pruning (Synthetic)',
    description: 'Practice pruning conditions in adversarial search.',
    task_type: 'REVIEW',
    subject_id: MOCK_SUBJECT_ID,
    subject_code: MOCK_SUBJECT_CODE,
    subject_name: MOCK_SUBJECT_NAME,
    module: 'Module 2',
    topic: 'Alpha Beta Pruning',
    estimated_minutes: 10,
    status: 'PENDING',
    created_at: '2026-12-06T08:00:00Z',
    verification_required: true,
    verification_status: 'VERIFICATION_REQUIRED',
  };
}

export function getMockDailyTaskVerificationQuiz(): DailyTaskVerificationQuizResponse {
  return {
    quiz_id: 'demo-dt-quiz-1',
    task_id: 'demo-task-1',
    title: 'Verification Test: Alpha Beta Pruning',
    description: 'Synthetic verification quiz.',
    question_count: 1,
    estimated_minutes: 5,
    message: 'Synthetic verification test ready.',
    questions: [
      {
        id: 'demo-dt-q1',
        question_order: 1,
        question_type: 'MCQ',
        question_text: 'Pruning occurs in alpha-beta search whenever which condition holds?',
        options: ['A) alpha >= beta', 'B) alpha < beta', 'C) depth == 0', 'D) beta == +infinity'],
      },
    ],
  };
}

export function getMockDailyTaskVerificationResult(
  answers: Array<{ question_id: string; answer: string }>
): DailyTaskVerificationResult {
  const ans = answers[0]?.answer || '';
  const ok = ans.includes('alpha >= beta');
  return {
    task: {
      ...getMockDailyTask(),
      status: ok ? 'COMPLETED' : 'PENDING',
      verification_status: ok ? 'PASSED' : 'NEEDS_REVIEW',
      verification_score: ok ? 100 : 0,
    },
    passed: ok,
    score: ok ? 1 : 0,
    total_questions: 1,
    percentage: ok ? 100 : 0,
    passing_threshold: 70,
    weak_concepts: ok ? [] : ['Alpha Beta Pruning'],
    earned_points: ok ? 15 : 0,
    message: ok ? 'Verification passed (synthetic).' : 'Verification needs review (synthetic).',
    results: [
      {
        question_id: 'demo-dt-q1',
        question_order: 1,
        question_type: 'MCQ',
        question_text: 'Pruning occurs in alpha-beta search whenever which condition holds?',
        student_answer: ans,
        correct_answer: 'A) alpha >= beta',
        is_correct: ok,
        score: ok ? 1 : 0,
        explanation: 'When alpha >= beta, the current subtree cannot affect the minimax value.',
      },
    ],
  };
}
