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

export type MockScenarioId = 'ok' | 'empty' | 'insufficient_evidence' | 'no_weights' | 'fallback';

const MOCK_SUBJECT_ID = 'demo-cst201';
const MOCK_SUBJECT_CODE = 'CST201';
const MOCK_SUBJECT_NAME = 'Data Structures (Synthetic Demo)';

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
    active_semester: 'S3',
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
        semester: 'S3',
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
  examDate?: string | null,
  subjectMeta?: { code?: string; name?: string }
): MasterySummaryResponse {
  const assumed = !examDate;
  const effDate = examDate || '2026-12-27';
  const scenario = currentScenario;
  const subjectCode = subjectMeta?.code || MOCK_SUBJECT_CODE;
  const subjectName = subjectMeta?.name || MOCK_SUBJECT_NAME;

  if (scenario === 'empty') {
    return {
      subject_id: subjectId || MOCK_SUBJECT_ID,
      subject_code: subjectCode,
      subject_name: subjectName,
      exam_date: effDate,
      assumed_exam_date: assumed,
      reliability: 'insufficient_evidence',
      weights_confidence: 'high',
      student_events_count: 0,
      min_events_required: 20,
      projected_score: null,
      available_marks: null,
      projected_share: null,
      per_module: [],
      uncertainty_note:
        'No answer events recorded in this subject yet (minimum 20 required for a reliable projected exam score). Start practicing to unlock your projection.',
      streak: {
        current_streak: 0,
        freezes_available: 0,
        freezes_earned: 0,
        freezes_used: 0,
        total_review_days: 0,
      },
      mastered_concepts_count: 0,
      mastery_xp_total: 0,
      mastery_xp_today: 0,
      daily_xp_cap: 100,
      recent_badges: [],
      calibration: null,
      rated_answers_count: 0,
      calibration_min_rated: 20,
    };
  }

  if (scenario === 'insufficient_evidence') {
    return {
      subject_id: subjectId || MOCK_SUBJECT_ID,
      subject_code: subjectCode,
      subject_name: subjectName,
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
      subject_code: subjectCode,
      subject_name: subjectName,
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
    subject_code: subjectCode,
    subject_name: subjectName,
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
  examDate?: string | null,
  subjectMeta?: { code?: string; name?: string }
): AdaptivePlanV2Response {
  const assumed = !examDate;
  const effDate = examDate || '2026-12-27';
  const scenario = currentScenario;
  const resolvedSubjectId = subjectId || MOCK_SUBJECT_ID;
  const subjectCode = subjectMeta?.code || MOCK_SUBJECT_CODE;
  const subjectName = subjectMeta?.name || MOCK_SUBJECT_NAME;

  if (
    scenario === 'fallback' ||
    scenario === 'empty' ||
    scenario === 'insufficient_evidence' ||
    scenario === 'no_weights'
  ) {
    const reliability =
      scenario === 'no_weights'
        ? 'no_weights'
        : scenario === 'insufficient_evidence' || scenario === 'empty'
        ? 'insufficient_evidence'
        : 'ok';
    return {
      subject_id: resolvedSubjectId,
      subject_code: subjectCode,
      subject_name: subjectName,
      minutes_budget: minutes,
      minutes_used: 30,
      total_expected_marks_gained: 0,
      exam_date: effDate,
      assumed_exam_date: assumed,
      weights_confidence: scenario === 'no_weights' ? 'none' : 'high',
      weights_papers_count: scenario === 'no_weights' ? 0 : 3,
      weights_tagged_items_count: scenario === 'no_weights' ? 0 : 12,
      student_events_count: scenario === 'empty' ? 0 : scenario === 'insufficient_evidence' ? 8 : 24,
      reliability,
      fallback_used: true,
      arm: 'control',
      policy_name: 'fallback',
      parameters_version: 'm1_default_v1+p5e_eb_v1',
      reason: 'Using standard adaptive recommendations until enough evidence and weights are present.',
      items: [
        {
          concept_id: 'demo-c-2',
          concept_key: `${resolvedSubjectId}:stack and queue applications`,
          display_name: 'Stack & Queue Applications',
          module: 'Module 2',
          activity_name: 'REVIEW',
          minutes: 15,
          expected_marks_gained: 0,
          p_exam_before: null,
          p_exam_after: null,
          predicted_recall_now: null,
          days_since_last_practice: null,
          weight: 0,
          evidence_count: scenario === 'empty' ? 0 : 2,
          weight_papers_count: 0,
          weight_items_count: 0,
          reason: 'Recommended from core Module 2 syllabus priorities (standard recommender).',
        },
        {
          concept_id: 'demo-c-5',
          concept_key: `${resolvedSubjectId}:binary search trees`,
          display_name: 'Binary Search Trees',
          module: 'Module 3',
          activity_name: 'QUIZ',
          minutes: 15,
          expected_marks_gained: 0,
          p_exam_before: null,
          p_exam_after: null,
          predicted_recall_now: null,
          days_since_last_practice: null,
          weight: 0,
          evidence_count: scenario === 'empty' ? 0 : 1,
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
      concept_key: `${resolvedSubjectId}:stack and queue applications`,
      display_name: 'Stack & Queue Applications',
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
        'Stack & Queue Applications was last practiced 7.2 days ago with 56% recall now (5 events; weight 18.0 marks from 4 papers/6 items); an 8-minute quiz 4 lifts exam recall from 44% to 62% (+2.84 expected marks).',
    },
    {
      concept_id: 'demo-c-5',
      concept_key: `${resolvedSubjectId}:binary search trees`,
      display_name: 'Binary Search Trees',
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
        'Binary Search Trees was last practiced 11.4 days ago with 42% recall now (3 events; weight 22.0 marks from 4 papers/7 items); a 6-minute quiz 3 lifts exam recall from 38% to 52% (+2.15 expected marks).',
    },
    {
      concept_id: 'demo-c-6',
      concept_key: `${resolvedSubjectId}:avl tree rotations`,
      display_name: 'AVL Tree Rotations',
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
        'AVL Tree Rotations was last practiced 3.5 days ago with 72% recall now (6 events; weight 22.0 marks from 4 papers/6 items); a 4-minute quick review 2 lifts exam recall from 51% to 64% (+1.48 expected marks).',
    },
    {
      concept_id: 'demo-c-3',
      concept_key: `${resolvedSubjectId}:infix to postfix`,
      display_name: 'Infix to Postfix',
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
        'Infix to Postfix has no prior practice (weight 16.0 marks from 3 papers/4 items); an 8-minute quiz 4 lifts predicted exam recall from 38% to 53% (+1.12 expected marks).',
    },
  ];

  const items = minutes <= 20 ? allItems.slice(0, 2) : minutes >= 90 ? allItems : allItems.slice(0, 3);
  const used = items.reduce((acc, it) => acc + it.minutes, 0);
  const gain = items.reduce((acc, it) => acc + it.expected_marks_gained, 0);

  return {
    subject_id: resolvedSubjectId,
    subject_code: subjectCode,
    subject_name: subjectName,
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
  examDate?: string | null,
  subjectMeta?: { code?: string; name?: string }
): AdaptiveConceptsResponse {
  const assumed = !examDate;
  const effDate = examDate || '2026-12-27';
  const horizon = 21;
  const resolvedSubjectId = subjectId || MOCK_SUBJECT_ID;
  const subjectCode = subjectMeta?.code || MOCK_SUBJECT_CODE;
  const subjectName = subjectMeta?.name || MOCK_SUBJECT_NAME;
  const isEmpty = currentScenario === 'empty';
  return {
    subject_id: resolvedSubjectId,
    subject_code: subjectCode,
    subject_name: subjectName,
    exam_date: effDate,
    assumed_exam_date: assumed,
    horizon_days: horizon,
    review_threshold: 0.8,
    reliability:
      currentScenario === 'no_weights'
        ? 'no_weights'
        : currentScenario === 'insufficient_evidence' || isEmpty
        ? 'insufficient_evidence'
        : 'ok',
    weights_confidence: currentScenario === 'no_weights' ? 'none' : 'high',
    weights_papers_count: currentScenario === 'no_weights' ? 0 : 4,
    weights_tagged_items_count: currentScenario === 'no_weights' ? 0 : 28,
    student_events_count: isEmpty ? 0 : currentScenario === 'insufficient_evidence' ? 8 : 34,
    concepts: [
      {
        concept_id: 'demo-c-1',
        concept_key: `${resolvedSubjectId}:asymptotic complexity`,
        display_name: 'Asymptotic Complexity',
        module: 'Module 1',
        weight: 12.0,
        evidence_count: isEmpty ? 0 : 9,
        last_practiced_at: isEmpty ? null : '2026-12-05T15:00:00Z',
        predicted_recall_now: isEmpty ? 0.375 : 0.89,
        p_exam: isEmpty ? 0.375 : 0.81,
        has_history: !isEmpty,
        forgetting_curve: isEmpty
          ? Array.from({ length: horizon + 1 }, (_, d) => ({ day_offset: d, recall: 0.375 }))
          : buildCurve(0.89, 28, horizon),
        review_due_in_days: isEmpty ? 0 : 9.4,
      },
      {
        concept_id: 'demo-c-4',
        concept_key: `${resolvedSubjectId}:linked list operations`,
        display_name: 'Linked List Operations',
        module: 'Module 1',
        weight: 10.0,
        evidence_count: isEmpty ? 0 : 6,
        last_practiced_at: isEmpty ? null : '2026-12-04T10:00:00Z',
        predicted_recall_now: isEmpty ? 0.375 : 0.84,
        p_exam: isEmpty ? 0.375 : 0.72,
        has_history: !isEmpty,
        forgetting_curve: isEmpty
          ? Array.from({ length: horizon + 1 }, (_, d) => ({ day_offset: d, recall: 0.375 }))
          : buildCurve(0.84, 15, horizon),
        review_due_in_days: isEmpty ? 0 : 3.1,
      },
      {
        concept_id: 'demo-c-2',
        concept_key: `${resolvedSubjectId}:stack and queue applications`,
        display_name: 'Stack & Queue Applications',
        module: 'Module 2',
        weight: 18.0,
        evidence_count: isEmpty ? 0 : 5,
        last_practiced_at: isEmpty ? null : '2026-11-29T12:00:00Z',
        predicted_recall_now: isEmpty ? 0.375 : 0.56,
        p_exam: isEmpty ? 0.375 : 0.44,
        has_history: !isEmpty,
        forgetting_curve: isEmpty
          ? Array.from({ length: horizon + 1 }, (_, d) => ({ day_offset: d, recall: 0.375 }))
          : buildCurve(0.56, 7, horizon),
        review_due_in_days: 0,
      },
      {
        concept_id: 'demo-c-3',
        concept_key: `${resolvedSubjectId}:infix to postfix`,
        display_name: 'Infix to Postfix',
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
        concept_key: `${resolvedSubjectId}:binary search trees`,
        display_name: 'Binary Search Trees',
        module: 'Module 3',
        weight: 22.0,
        evidence_count: isEmpty ? 0 : 3,
        last_practiced_at: isEmpty ? null : '2026-11-25T09:00:00Z',
        predicted_recall_now: isEmpty ? 0.375 : 0.42,
        p_exam: isEmpty ? 0.375 : 0.38,
        has_history: !isEmpty,
        forgetting_curve: isEmpty
          ? Array.from({ length: horizon + 1 }, (_, d) => ({ day_offset: d, recall: 0.375 }))
          : buildCurve(0.42, 5, horizon),
        review_due_in_days: 0,
      },
      {
        concept_id: 'demo-c-6',
        concept_key: `${resolvedSubjectId}:avl tree rotations`,
        display_name: 'AVL Tree Rotations',
        module: 'Module 3',
        weight: 22.0,
        evidence_count: isEmpty ? 0 : 6,
        last_practiced_at: isEmpty ? null : '2026-12-03T16:00:00Z',
        predicted_recall_now: isEmpty ? 0.375 : 0.72,
        p_exam: isEmpty ? 0.375 : 0.51,
        has_history: !isEmpty,
        forgetting_curve: isEmpty
          ? Array.from({ length: horizon + 1 }, (_, d) => ({ day_offset: d, recall: 0.375 }))
          : buildCurve(0.72, 10, horizon),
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
    1: 'This question tests how AVL trees maintain logarithmic height after an insertion.',
    2: 'In your Module 3 notes (p. 14), an AVL tree checks the balance factor (height(left) - height(right)) at each ancestor and applies single or double rotations when |bf| > 1.',
    3: 'Step 1: Identify whether the imbalance is LL, RR, LR, or RL based on the insertion path. Single rotations fix LL/RR, while LR/RL require two rotations.',
    4: 'Full Solution: When a node is inserted into the left subtree of a right child (RL case), perform a Right rotation on the right child followed by a Left rotation on the unbalanced node.\n\nAnswer: B) Right-Left (RL) double rotation',
  };

  return {
    level: payload.level,
    hint: hintsByLevel[payload.level] || hintsByLevel[1],
    citations: [
      {
        document_id: 'demo-doc-1',
        document_title: 'CST201 Data Structures Lecture Notes (Synthetic)',
        subject_code: MOCK_SUBJECT_CODE,
        module: 'Module 3',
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
  let activeTopic = 'AVL Tree Rotations';
  let activeModule = req?.module || 'Module 3';

  if (targetedConceptId) {
    if (targetedConceptId === 'demo-c-fallback') {
      conceptTargeting = 'fallback_module';
    } else {
      conceptTargeting = 'targeted';
      const names: Record<string, { topic: string; mod: string }> = {
        'demo-c-1': { topic: 'Asymptotic Complexity', mod: 'Module 1' },
        'demo-c-4': { topic: 'Linked List Operations', mod: 'Module 1' },
        'demo-c-2': { topic: 'Stack & Queue Applications', mod: 'Module 2' },
        'demo-c-3': { topic: 'Infix to Postfix', mod: 'Module 2' },
        'demo-c-5': { topic: 'Binary Search Trees', mod: 'Module 3' },
        'demo-c-6': { topic: 'AVL Tree Rotations', mod: 'Module 3' },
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
    title: `CST201 ${activeModule} Synthetic Practice`,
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
        question_text: 'Which rotation restores AVL balance when a node is inserted into the left subtree of a right child?',
        options: [
          'A) Single Left (LL) rotation',
          'B) Right-Left (RL) double rotation',
          'C) Single Right (RR) rotation',
          'D) Left-Right (LR) double rotation',
        ],
        subject_code: MOCK_SUBJECT_CODE,
        module: 'Module 3',
        topic: 'AVL Tree Rotations',
        source_type: 'AI_GENERATED',
        question_source: targetedConceptId ? 'bank' : undefined,
        possible_points: 4,
      },
      {
        id: 'demo-q-2',
        question_order: 2,
        question_type: 'MCQ',
        question_text: 'What is the worst-case time complexity of searching for a key in a balanced AVL tree with n nodes?',
        options: [
          'A) O(1)',
          'B) O(log n)',
          'C) O(n)',
          'D) O(n log n)',
        ],
        subject_code: MOCK_SUBJECT_CODE,
        module: 'Module 3',
        topic: 'Binary Search Trees',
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
    semester: 'S3',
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
  const c1 = q1Ans.includes('Right-Left (RL)');
  const c2 = q2Ans.includes('O(log n)');
  const score = (c1 ? 1 : 0) + (c2 ? 1 : 0);
  return {
    attempt_id: 'demo-att-1',
    practice_id: 'demo-ep-1',
    score,
    total_questions: 2,
    correct_answers: score,
    percentage: (score / 2) * 100,
    weak_topics: score < 2 ? ['AVL Tree Rotations'] : [],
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
        question_text: 'Which rotation restores AVL balance when a node is inserted into the left subtree of a right child?',
        student_answer: q1Ans,
        correct_answer: 'B) Right-Left (RL) double rotation',
        is_correct: c1,
        score: c1 ? 1 : 0,
        explanation: 'An RL imbalance requires a right rotation on the right child followed by a left rotation on the unbalanced node.',
        source_type: 'AI_GENERATED',
        module: 'Module 3',
        topic: 'AVL Tree Rotations',
        possible_points: 4,
        earned_points: c1 ? 4 : 0,
      },
      {
        question_id: 'demo-q-2',
        question_order: 2,
        question_type: 'MCQ',
        question_text: 'What is the worst-case time complexity of searching for a key in a balanced AVL tree with n nodes?',
        student_answer: q2Ans,
        correct_answer: 'B) O(log n)',
        is_correct: c2,
        score: c2 ? 1 : 0,
        explanation: 'Because AVL trees keep height O(log n), search takes O(log n) worst-case time.',
        source_type: 'PYQ',
        exam_year: 2024,
        module: 'Module 3',
        topic: 'Binary Search Trees',
        possible_points: 4,
        earned_points: c2 ? 4 : 0,
      },
    ],
  };
}

export function getMockTodayQuiz(): Quiz {
  return {
    id: 'demo-quiz-1',
    title: 'CST201 Daily Knowledge Check (Synthetic)',
    description: 'Offline mock knowledge check.',
    subject_code: MOCK_SUBJECT_CODE,
    subject_name: MOCK_SUBJECT_NAME,
    module: 'Module 2',
    topic: 'Stack & Queue Applications',
    status: 'PENDING',
    question_count: 1,
    estimated_minutes: 5,
    created_at: '2026-12-06T09:00:00Z',
    questions: [
      {
        id: 'demo-kc-q1',
        question_order: 1,
        question_type: 'MCQ',
        question_text: 'Which data structure is used to convert an infix expression to postfix?',
        options: [
          'A) Stack',
          'B) Queue',
          'C) Min-Heap',
          'D) Adjacency Matrix',
        ],
        module: 'Module 2',
        topic: 'Stack & Queue Applications',
        possible_points: 4,
      },
    ],
  };
}

export function getMockQuizSubmitResult(answers: Array<{ question_id: string; answer: string }>): QuizSubmitResult {
  const ans = answers[0]?.answer || '';
  const ok = ans.includes('Stack');
  return {
    attempt_id: 'demo-kc-att-1',
    quiz_id: 'demo-quiz-1',
    score: ok ? 1 : 0,
    total_questions: 1,
    correct_answers: ok ? 1 : 0,
    percentage: ok ? 100 : 0,
    weak_topics: ok ? [] : ['Stack & Queue Applications'],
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
        question_text: 'Which data structure is used to convert an infix expression to postfix?',
        student_answer: ans,
        correct_answer: 'A) Stack',
        is_correct: ok,
        score: ok ? 1 : 0,
        explanation: 'A stack holds operators and parentheses by precedence during shunting-yard infix-to-postfix conversion.',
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
    title: 'Review AVL Tree Rotations (Synthetic)',
    description: 'Practice single and double rotations for height-balanced trees.',
    task_type: 'REVIEW',
    subject_id: MOCK_SUBJECT_ID,
    subject_code: MOCK_SUBJECT_CODE,
    subject_name: MOCK_SUBJECT_NAME,
    module: 'Module 3',
    topic: 'AVL Tree Rotations',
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
    title: 'Verification Test: AVL Tree Rotations',
    description: 'Synthetic verification quiz.',
    question_count: 1,
    estimated_minutes: 5,
    message: 'Synthetic verification test ready.',
    questions: [
      {
        id: 'demo-dt-q1',
        question_order: 1,
        question_type: 'MCQ',
        question_text: 'What is the allowed range of balance factor (height(left) - height(right)) for any node in an AVL tree?',
        options: ['A) -1, 0, or +1', 'B) -2 to +2', 'C) 0 or +1 only', 'D) Any integer'],
      },
    ],
  };
}

export function getMockDailyTaskVerificationResult(
  answers: Array<{ question_id: string; answer: string }>
): DailyTaskVerificationResult {
  const ans = answers[0]?.answer || '';
  const ok = ans.includes('-1, 0, or +1');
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
    weak_concepts: ok ? [] : ['AVL Tree Rotations'],
    earned_points: ok ? 15 : 0,
    message: ok ? 'Verification passed (synthetic).' : 'Verification needs review (synthetic).',
    results: [
      {
        question_id: 'demo-dt-q1',
        question_order: 1,
        question_type: 'MCQ',
        question_text: 'What is the allowed range of balance factor (height(left) - height(right)) for any node in an AVL tree?',
        student_answer: ans,
        correct_answer: 'A) -1, 0, or +1',
        is_correct: ok,
        score: ok ? 1 : 0,
        explanation: 'An AVL tree maintains |height(left) - height(right)| <= 1 at every node.',
      },
    ],
  };
}
