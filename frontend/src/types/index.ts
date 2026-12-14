export type Theme = 'dark' | 'light';
export type Subject = {
  id: string; code: string; name: string; shortName: string; icon: string;
  accent: string; progress: number; unitsCompleted: number; unitsTotal: number; weak?: boolean;
};
export type ChatSourceItem = { title: string; module?: string; topic?: string; page?: number; slide?: number; source_type?: string; score?: number };
export type ChatMessage = { id: string; role: 'user' | 'assistant'; content: string; sources?: ChatSourceItem[]; createdAt: string; isGenerating?: boolean };
export type ChatSession = { id: string; user_id: string; title: string; created_at: string; updated_at: string };

export type Achievement = { id: string; title: string; description: string; icon: string; progress?: number; unlocked: boolean; earnedAt?: string };
export type PracticeItem = { id: string; type: 'mcq' | 'short' | 'truefalse'; subject: string; topic: string; question: string; options?: string[]; answer: string; points: number; explanation: string };
export type User = {
  id: string;
  username: string;
  email: string;
  role: string;
  is_active: boolean;
  branch: string;
  active_semester: string;
  created_at: string;
  total_points?: number;
  current_streak?: number;
};
export type Profile = {
  id: string;
  username: string;
  email: string;
  role: string;
  branch: string;
  active_semester: string;
  total_points?: number;
  current_streak?: number;
};

export type AcademicSubject = {
  id: string;
  branch: string;
  semester: string;
  code: string;
  name: string;
  description?: string | null;
  created_at: string;
  updated_at: string;
  document_count: number;
};

export type QualitySeverity = 'LOW' | 'MEDIUM' | 'HIGH';

export type DocumentReadinessStatus =
  | 'READY'
  | 'PROCESSING'
  | 'FAILED'
  | 'EMPTY'
  | 'OUTDATED'
  | 'DUPLICATE_CANDIDATE';

export type QualityIssue = {
  code: string;
  severity: QualitySeverity;
  message: string;
  field?: string | null;
};

export type StairMetadataSummary = {
  branch?: string | null;
  semester?: string | null;
  subject?: string | null;
  subject_code?: string | null;
  module?: number | string | null;
  document_type?: string | null;
  is_valid: boolean;
  errors: string[];
};

export type DocumentVersionInfo = {
  id: string;
  version_number: number;
  storage_path: string;
  created_at: string;
  is_active: boolean;
};

export type DocumentQualityResponse = {
  document_id: string;
  title: string;
  file_name?: string | null;
  subject: string;
  subject_id: string;
  document_type: string;
  version: number;
  status: DocumentReadinessStatus;
  processing_status?: string;
  chunks: number;
  embedded_chunks: number;
  readiness: boolean;
  stair: StairMetadataSummary;
  issues: QualityIssue[];
  processing_error?: string | null;
  uploaded_at: string;
  processed_at?: string | null;
  storage_path?: string | null;
  file_url?: string | null;
  versions: DocumentVersionInfo[];
};

export type ContentHealthResponse = {
  documents: {
    total: number;
    completed: number;
    processing: number;
    failed: number;
  };
  chunks: {
    total: number;
    embedded: number;
  };
  subjects: {
    with_content: number;
    without_content: number;
  };
  issues: {
    duplicate_candidates: number;
    outdated_candidates: number;
  };
  summary: {
    processing_success_rate: number;
    documents_without_chunks: number;
    documents_with_failed_processing: number;
    ready_documents: number;
  };
};

export type QdrantConsistencyResponse = {
  document_id: string;
  title: string;
  db_chunks: number;
  qdrant_points: number;
  is_consistent: boolean;
  issues: QualityIssue[];
};

export type AcademicDocument = {
  id: string;
  subject_id: string;
  subject_code?: string;
  subject_name?: string;
  title: string;
  document_type: 'notes' | 'syllabus' | 'pyq';
  file_name: string;
  storage_path?: string;
  file_url: string;
  uploaded_by?: string;
  processing_status?: 'UPLOADED' | 'PROCESSING' | 'COMPLETED' | 'FAILED' | string;
  readiness_status?: DocumentReadinessStatus | string;
  chunk_count?: number;
  embedded_chunk_count?: number;
  readiness?: boolean;
  issues?: QualityIssue[];
  created_at: string;
  updated_at?: string;
  versions?: Array<{
    id: string;
    document_id: string;
    version_number: number;
    storage_path: string;
    created_at: string;
  }>;
};

export type DocumentProcessingJob = {
  id: string;
  document_id: string;
  status: 'UPLOADED' | 'PROCESSING' | 'COMPLETED' | 'FAILED';
  processing_started_at?: string | null;
  processing_completed_at?: string | null;
  error_message?: string | null;
  created_at: string;
  updated_at: string;
};

export type ProcessingStatusResponse = {
  document_id: string;
  job_id?: string | null;
  status: 'UPLOADED' | 'PROCESSING' | 'COMPLETED' | 'FAILED' | string;
  chunk_count: number;
  processing_started_at?: string | null;
  processing_completed_at?: string | null;
  error_message?: string | null;
  collection_name?: string | null;
};

export type AdminStats = {
  total_subjects: number;
  total_documents: number;
  by_type: {
    notes: number;
    syllabus: number;
    pyq: number;
  };
};

export type QuizQuestion = {
  id: string;
  question_order: number;
  question_type: 'MCQ' | 'TRUE_FALSE' | 'SHORT_ANSWER';
  question_text: string;
  options?: string[];
  module?: string;
  topic?: string;
  possible_points?: number;
};

export type Quiz = {
  id: string;
  title: string;
  description: string;
  subject_code?: string;
  subject_name?: string;
  module?: string;
  topic?: string;
  status: 'PENDING' | 'IN_PROGRESS' | 'COMPLETED' | 'EXPIRED' | 'SKIPPED';
  question_count: number;
  estimated_minutes: number;
  created_at: string;
  completed_at?: string;
  questions: QuizQuestion[];
};

export type QuizQuestionResult = {
  question_id: string;
  question_order: number;
  question_type: string;
  question_text: string;
  student_answer: string;
  correct_answer: string;
  is_correct: boolean;
  score: number;
  feedback?: string;
  explanation?: string;
  possible_points?: number;
  earned_points?: number;
};

export type QuizSubmitResult = {
  attempt_id: string;
  quiz_id: string;
  score: number;
  total_questions: number;
  correct_answers: number;
  percentage: number;
  results: QuizQuestionResult[];
  weak_topics: string[];
  message: string;
  earned_points?: number;
  streak_bonus?: number;
  new_streak?: number;
  updated_total_points?: number;
  newly_unlocked_badges?: any[];
};

export type QuizHistoryItem = {
  id: string;
  title: string;
  subject_code?: string;
  module?: string;
  topic?: string;
  status: string;
  question_count: number;
  score?: number;
  percentage?: number;
  created_at: string;
  completed_at?: string;
};

export type ProgressOverview = {
  subjects_active: number;
  topics_studied: number;
  grounded_activities: number;
  tasks_completed: number;
  tasks_generated: number;
  quizzes_completed: number;
  average_quiz_percentage: number | null;
  weak_topics_count: number;
  exam_practices_completed?: number;
  pyqs_completed?: number;
  average_exam_practice_percentage?: number | null;
  recommendations: string[];
  overall_mastery_percentage?: number | null;
};

export type SubjectProgressItem = {
  subject_id: string;
  subject_code: string;
  subject_name: string;
  semester?: string;
  branch?: string;
  status: 'ACTIVE' | 'NOT_STARTED';
  topics_studied: number;
  grounded_activity_count: number;
  tasks_completed: number;
  quizzes_completed: number;
  average_quiz_percentage: number | null;
  last_activity_at?: string | null;
  weak_topic_count: number;
  practice_attempts?: number;
  practice_completed?: number;
  practice_average_score?: number | null;
  mastery_percentage?: number;
  practice_competency?: number;
  topic_coverage?: number;
  topics_covered?: number;
  topics_total?: number;
  modules_breakdown?: Array<{
    module: string;
    attempts_count: number;
    avg_score: number | null;
    mastery_percentage: number;
  }>;
  pyq_readiness?: number | null;
  weak_topic_recovery?: number;
  pyq_available?: boolean;
  document_count?: number;
};

export type SubjectTopicProgress = {
  topic: string;
  module?: string;
  activity_count: number;
  quiz_count: number;
  average_quiz_percentage: number | null;
  needs_review: boolean;
  last_studied_at?: string | null;
};

export type SubjectDetail = {
  subject: {
    id: string;
    code: string;
    name: string;
    semester?: string;
    branch?: string;
    description?: string;
  };
  statistics: {
    topics_studied: number;
    grounded_activities: number;
    tasks_completed: number;
    quizzes_completed: number;
    average_quiz_percentage: number | null;
    weak_topic_count: number;
    last_activity_at?: string | null;
  };
  topics: SubjectTopicProgress[];
  recent_activities: RecentActivityItem[];
  weak_topics: string[];
};

export type TopicProgressItem = {
  topic: string;
  subject_id?: string;
  subject_code?: string;
  module?: string;
  activity_count: number;
  quiz_attempt_count: number;
  quiz_average_percentage: number | null;
  tasks_completed: number;
  last_studied_at?: string | null;
  incorrect_answer_count: number;
  needs_review: boolean;
  review_reason?: string | null;
};

export type WeakTopicItem = {
  topic: string;
  subject_code?: string;
  module?: string;
  quiz_average_percentage?: number | null;
  incorrect_answers: number;
  reason: string;
  detected_at?: string | null;
};

export type RecentActivityItem = {
  id: string;
  activity_type: string;
  source: string;
  subject_code?: string;
  subject_name?: string;
  module?: string;
  topic?: string;
  query?: string;
  created_at: string;
  metadata?: Record<string, any>;
};

export type QuizPerformance = {
  total_quizzes_generated: number;
  quizzes_completed: number;
  average_score: number | null;
  average_percentage: number | null;
  highest_percentage: number | null;
  lowest_percentage: number | null;
  recent_attempts: Array<{
    attempt_id: string;
    quiz_id: string;
    title: string;
    subject_code?: string;
    score: number;
    total_questions: number;
    percentage: number;
    completed_at?: string;
    weak_topics: string[];
  }>;
  subject_performance: Array<{
    subject_code: string;
    subject_name?: string;
    quizzes_completed: number;
    average_percentage: number;
  }>;
  weak_topics: string[];
};

export type TaskPerformance = {
  tasks_generated: number;
  tasks_completed: number;
  tasks_skipped: number;
  tasks_pending: number;
  completion_percentage: number | null;
  recent_completed_tasks: Array<{
    task_id: string;
    title: string;
    task_type: string;
    subject_code?: string;
    module?: string;
    topic?: string;
    status: string;
    completed_at?: string;
  }>;
};

export type AdaptiveSubjectInfo = {
  id?: string;
  code: string;
  name: string;
};

export type AdaptiveRecommendation = {
  recommendation_type: string;
  priority: 'HIGH' | 'MEDIUM' | 'LOW' | string;
  subject_id?: string | null;
  subject_code?: string | null;
  subject_name?: string | null;
  subject?: AdaptiveSubjectInfo | null;
  module?: string | null;
  topic?: string | null;
  reason: string;
  suggested_activity: 'QUIZ' | 'REVIEW' | 'RECALL' | 'EXPLAIN' | 'APPLICATION' | string;
  estimated_minutes: number;
  source: string;
  generated_from?: string | null;
};

export type AdaptiveNextResponse = {
  has_recommendation: boolean;
  recommendation_type?: string | null;
  priority?: 'HIGH' | 'MEDIUM' | 'LOW' | string | null;
  subject_id?: string | null;
  subject_code?: string | null;
  subject_name?: string | null;
  subject?: AdaptiveSubjectInfo | null;
  module?: string | null;
  topic?: string | null;
  reason?: string | null;
  suggested_activity?: string | null;
  estimated_minutes?: number;
  source?: string | null;
  generated_from?: string | null;
  message?: string | null;
};

export type AdaptiveRecommendationsResponse = {
  items: AdaptiveRecommendation[];
  total: number;
};

export type AdaptiveStudyPlanDay = {
  day: number;
  subject_code: string;
  subject_name?: string | null;
  module?: string | null;
  topic: string;
  activity: string;
  estimated_minutes: number;
  reason?: string | null;
};

export type AdaptiveStudyPlan = {
  duration_days: number;
  days: AdaptiveStudyPlanDay[];
};

export type ExamPracticeGenerateRequest = {
  subject_id: string;
  mode: 'SUBJECT_PRACTICE' | 'MODULE_PRACTICE' | 'WEAK_TOPIC_PRACTICE' | 'PYQ_PRACTICE' | string;
  module?: string | null;
  topic?: string | null;
  question_count?: number;
  year?: number | null;
  concept_id?: string | null;
};

export type ExamPracticeQuestion = {
  id: string;
  question_order: number;
  question_type: 'MCQ' | 'TRUE_FALSE' | 'SHORT_ANSWER' | string;
  question_text: string;
  options?: string[] | null;
  subject_code?: string | null;
  module?: string | null;
  topic?: string | null;
  source_type: 'PYQ' | 'AI_GENERATED' | string;
  exam_year?: number | null;
  question_source?: 'bank' | 'generated' | null;
  estimated_minutes?: number | null;
  possible_points?: number;
};

export type ExamPractice = {
  id: string;
  title: string;
  description: string;
  subject_id?: string | null;
  subject_code?: string | null;
  module?: string | null;
  topic?: string | null;
  quiz_type: string;
  mode: string;
  status: 'PENDING' | 'COMPLETED' | string;
  question_count: number;
  estimated_minutes: number;
  created_at: string;
  concept_targeting?: 'targeted' | 'fallback_module' | 'off';
  question_source?: 'bank' | 'mixed' | 'generated' | null;
  questions: ExamPracticeQuestion[];
};

export type ExamPracticeQuestionResult = {
  question_id: string;
  question_order: number;
  question_type: string;
  question_text: string;
  student_answer?: string | null;
  correct_answer: string;
  is_correct: boolean;
  score: number;
  feedback?: string | null;
  explanation?: string | null;
  source_type: string;
  exam_year?: number | null;
  module?: string | null;
  topic?: string | null;
  subject_code?: string | null;
  source_document?: string | null;
  why_it_matters?: string | null;
  possible_points?: number;
  earned_points?: number;
};

export type BadgeItem = {
  id: string;
  name: string;
  description: string;
  category: string;
  rarity: 'COMMON' | 'RARE' | 'EPIC' | 'LEGENDARY' | string;
  icon: string;
  bonus_points: number;
  unlocked: boolean;
  unlocked_at?: string | null;
  progress_pct: number;
};

export type BadgesListResponse = {
  badges: BadgeItem[];
  total_unlocked: number;
  total_badges: number;
};

export type LeaderboardEntry = {
  rank: number;
  user_id: string;
  display_name: string;
  total_points: number;
  current_streak: number;
  accuracy_pct: number;
  is_current_user: boolean;
};

export type LeaderboardResponse = {
  semester: string;
  branch: string;
  cohort_size: number;
  top_entries: LeaderboardEntry[];
  current_user_entry?: LeaderboardEntry | null;
};

export type SubmissionGamificationResult = {
  earned_points: number;
  streak_bonus: number;
  new_streak: number;
  updated_total_points: number;
  newly_unlocked_badges: BadgeItem[];
};

export type DashboardSummaryResponse = {
  active_semester: string;
  branch: string;
  overview: ProgressOverview;
  active_subjects: SubjectProgressItem[];
  today_task?: DailyTask | null;
  recent_activity: RecentActivityItem[];
  total_points: number;
  current_streak: number;
};

export type ExamPracticeResult = {
  attempt_id: string;
  practice_id: string;
  score: number;
  total_questions: number;
  correct_answers: number;
  percentage: number;
  results: ExamPracticeQuestionResult[];
  weak_topics: string[];
  recommended_next?: AdaptiveRecommendation | null;
  message: string;
  earned_points?: number;
  streak_bonus?: number;
  new_streak?: number;
  updated_total_points?: number;
  newly_unlocked_badges?: BadgeItem[];
  gamification?: SubmissionGamificationResult | null;
};

export type ExamPracticeHistoryItem = {
  id: string;
  title: string;
  subject_code?: string | null;
  mode: string;
  status: string;
  question_count: number;
  score?: number | null;
  percentage?: number | null;
  source_type?: string | null;
  exam_year?: number | null;
  created_at: string;
  completed_at?: string | null;
};

export type ExamPracticeAvailability = {
  subject_id: string;
  subject_code: string;
  subject_name: string;
  semester?: string | null;
  branch?: string | null;
  modules: string[];
  has_notes: boolean;
  has_pyqs: boolean;
  available_years: number[];
};

export type ExamPracticeWeakTopic = {
  topic: string;
  subject_code?: string | null;
  module?: string | null;
  quiz_average_percentage?: number | null;
  incorrect_answers: number;
  reason?: string | null;
  detected_at?: string | null;
};

// Phase 7B: RAG Quality, Evaluation & Intelligence Types
export type RAGGroundingStatus = 'GROUNDED' | 'INSUFFICIENT_CONTEXT' | 'REJECTED' | 'LLM_GENERATED';

export type RAGOverview = {
  total_evaluated_queries: number;
  grounded_queries: number;
  insufficient_context_queries: number;
  rejected_queries: number;
  answer_generation_rate: number;
  average_retrieval_latency_ms: number;
  average_llm_latency_ms: number;
  average_total_latency_ms: number;
  average_top_retrieval_score: number;
  average_retrieved_chunks: number;
  unique_documents_used: number;
  unique_subjects_retrieved: number;
};

export type RAGQueryItem = {
  id: string;
  query: string;
  user_id?: string | null;
  subject_id?: string | null;
  subject_code?: string | null;
  retrieval_sufficient: boolean;
  retrieved_chunk_count: number;
  top_score?: number | null;
  average_retrieval_score?: number | null;
  retrieved_document_ids: string[];
  retrieved_chunk_ids: string[];
  retrieved_subjects: string[];
  retrieval_latency_ms?: number | null;
  llm_latency_ms?: number | null;
  total_latency_ms?: number | null;
  answer_generated: boolean;
  grounding_status: RAGGroundingStatus;
  citation_count: number;
  created_at: string;
};

export type RAGQueryListResponse = {
  items: RAGQueryItem[];
  total: number;
  limit: number;
  offset: number;
};

export type RAGFailuresResponse = {
  frequently_rejected_queries: {
    query: string;
    count: number;
    grounding_status: string;
    last_seen_at: string;
  }[];
  insufficient_context_queries: {
    query: string;
    count: number;
    grounding_status: string;
    last_seen_at: string;
  }[];
  low_scoring_queries: {
    query: string;
    top_score: number;
    grounding_status: string;
    created_at: string;
  }[];
  weak_coverage_subjects: {
    subject_code?: string | null;
    query_count: number;
    insufficient_count: number;
    failure_rate: number;
  }[];
};

export type RAGSubjectCoverageItem = {
  subject_id: string;
  subject_code: string;
  subject_name: string;
  semester?: string | null;
  branch?: string | null;
  total_documents: number;
  ready_documents: number;
  total_chunks: number;
  evaluated_queries: number;
  grounded_queries: number;
  insufficient_queries: number;
  grounding_rate: number;
};

export type RAGDocumentCoverageItem = {
  document_id: string;
  title: string;
  subject_code?: string | null;
  retrieval_count: number;
  last_retrieved_at?: string | null;
  is_never_retrieved: boolean;
};

export type RAGDocumentCoverageResponse = {
  total_documents: number;
  never_retrieved_count: number;
  top_retrieved_documents: RAGDocumentCoverageItem[];
  never_retrieved_documents: RAGDocumentCoverageItem[];
};

export type RAGLatencyPercentiles = {
  average: number;
  min: number;
  max: number;
  p50: number;
  p95: number;
};

export type RAGLatencyResponse = {
  retrieval_latency: RAGLatencyPercentiles;
  llm_latency: RAGLatencyPercentiles;
  total_latency: RAGLatencyPercentiles;
  sample_count: number;
};

export type RAGTopicCoverageItem = {
  module?: string | null;
  topic?: string | null;
  query_count: number;
  grounded_count: number;
  insufficient_count: number;
};

export type RAGCoverageResponse = {
  subjects: RAGSubjectCoverageItem[];
  topics: RAGTopicCoverageItem[];
};

export type RAGBenchmarkItem = {
  id: string;
  question: string;
  expected_subject_code?: string | null;
  expected_topic?: string | null;
  expected_module?: string | null;
  expected_document_ids?: string[] | null;
  expected_chunk_ids?: string[] | null;
  expected_answer?: string | null;
  category?: string | null;
  difficulty?: string | null;
  is_active: boolean;
  created_at: string;
};

export type RAGBenchmarkItemResult = {
  benchmark_id: string;
  question: string;
  expected_subject?: string | null;
  retrieved_subjects: string[];
  top_score: number;
  retrieval_sufficient: boolean;
  grounding_status: string;
  citation_count: number;
  is_subject_matched: boolean;
  retrieval_latency_ms: number;
};

export type RAGBenchmarkRunResponse = {
  total_evaluated: number;
  sufficient_retrieval_count: number;
  grounded_count: number;
  subject_match_count: number;
  average_retrieval_latency_ms: number;
  average_score: number;
  results: RAGBenchmarkItemResult[];
  note: string;
};

export type DailyTask = {
  id: string;
  user_id: string;
  subject_id?: string | null;
  document_id?: string | null;
  title: string;
  description: string;
  task_type: 'REVIEW' | 'EXPLAIN' | 'RECALL' | 'APPLICATION' | string;
  module?: string | null;
  topic?: string | null;
  estimated_minutes: number;
  status: 'PENDING' | 'COMPLETED' | 'SKIPPED';
  generated_from_activity_id?: string | null;
  created_at: string;
  completed_at?: string | null;
  subject_code?: string | null;
  subject_name?: string | null;
  verification_required?: boolean;
  passing_threshold?: number;
  verification_score?: number | null;
  verification_status?: string | null;
  verification_quiz_id?: string | null;
};

export type DailyTaskListResponse = {
  items: DailyTask[];
  total: number;
  limit: number;
  offset: number;
};

export type DailyTaskGenerateResponse = {
  task: DailyTask | null;
  message: string;
  already_existed: boolean;
};

export type DailyTaskActionResponse = {
  task: DailyTask;
  message: string;
};

export type AnswerTelemetryPayload = {
  question_id: string;
  answer: string;
  confidence?: number;
  response_ms?: number;
  hints_used?: number;
};

export type DailyTaskVerificationAnswer = AnswerTelemetryPayload;

export type DailyTaskVerificationQuestion = {
  id: string;
  question_order: number;
  question_type: string;
  question_text: string;
  options?: string[] | null;
};

export type DailyTaskVerificationQuizResponse = {
  quiz_id: string;
  task_id: string;
  title: string;
  description: string;
  question_count: number;
  estimated_minutes: number;
  questions: DailyTaskVerificationQuestion[];
  message: string;
};

export type DailyTaskVerificationResult = {
  task: DailyTask;
  passed: boolean;
  score: number;
  total_questions: number;
  percentage: number;
  passing_threshold: number;
  results: Array<{
    question_id: string;
    question_order: number;
    question_type: string;
    question_text: string;
    student_answer?: string | null;
    correct_answer: string;
    is_correct: boolean;
    score: number;
    feedback?: string | null;
    explanation?: string | null;
  }>;
  weak_concepts: string[];
  earned_points: number;
  message: string;
  gamification?: SubmissionGamificationResult | null;
};

export type PointHistoryItem = {
  id: string;
  points: number;
  category: string;
  activity_label: string;
  description: string;
  created_at: string;
  running_balance?: number | null;
};

export type PointHistoryResponse = {
  current_points: number;
  transactions: PointHistoryItem[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
};

export type StageAnswerResponse = {
  question_id: string;
  status: string;
};

export type NotificationItem = {
  id: string;
  type: string;
  title: string;
  message: string;
  link?: string | null;
  reference_id?: string | null;
  is_read: boolean;
  created_at: string;
};

export type NotificationListResponse = {
  items: NotificationItem[];
  unread_count: number;
  total: number;
};

// ==========================================
// Adaptive Plan, Mastery & Hint Tutor Types
// ==========================================

export type AdaptiveReliability = 'ok' | 'insufficient_evidence' | 'no_weights' | string;

export type AdaptivePlanItemResponse = {
  concept_id?: string | null;
  concept_key?: string | null;
  display_name: string;
  module?: string | null;
  activity_name: string;
  minutes: number;
  expected_marks_gained: number;
  p_exam_before?: number | null;
  p_exam_after?: number | null;
  predicted_recall_now?: number | null;
  days_since_last_practice?: number | null;
  weight: number;
  evidence_count: number;
  weight_papers_count: number;
  weight_items_count: number;
  reason: string;
};

export type AdaptivePlanV2Response = {
  subject_id: string;
  subject_code?: string | null;
  subject_name?: string | null;
  minutes_budget: number;
  minutes_used: number;
  total_expected_marks_gained: number;
  exam_date?: string | null;
  assumed_exam_date: boolean;
  weights_confidence: string;
  weights_papers_count: number;
  weights_tagged_items_count: number;
  student_events_count: number;
  reliability: AdaptiveReliability;
  fallback_used: boolean;
  arm: string;
  policy_name: string;
  parameters_version: string;
  reason?: string | null;
  items: AdaptivePlanItemResponse[];
};

export type MasteryModuleBreakdown = {
  module: string;
  projected_marks: number;
  available_marks: number;
  share: number;
  concept_count: number;
};

export type MasteryStreak = {
  current_streak: number;
  freezes_available: number;
  freezes_earned: number;
  freezes_used: number;
  total_review_days: number;
};

export type MasteryBadge = {
  id: string;
  name: string;
  description: string;
  rarity: string;
  unlocked_at: string;
};

export type MasteryCalibration = {
  score: number;
  rated_count: number;
  window_size: number;
  is_calibrated: boolean;
};

export type MasterySummaryResponse = {
  subject_id: string;
  subject_code?: string | null;
  subject_name?: string | null;
  exam_date: string;
  assumed_exam_date: boolean;
  reliability: AdaptiveReliability;
  weights_confidence: string;
  student_events_count: number;
  min_events_required: number;
  projected_score?: number | null;
  available_marks?: number | null;
  projected_share?: number | null;
  per_module: MasteryModuleBreakdown[];
  uncertainty_note: string;
  streak: MasteryStreak;
  mastered_concepts_count: number;
  mastery_xp_total: number;
  mastery_xp_today: number;
  daily_xp_cap: number;
  recent_badges: MasteryBadge[];
  calibration?: MasteryCalibration | null;
  rated_answers_count: number;
  calibration_min_rated: number;
};

export type ForgettingCurvePoint = {
  day_offset: number;
  recall: number;
};

export type ConceptViewItem = {
  concept_id?: string | null;
  concept_key: string;
  display_name: string;
  module?: string | null;
  weight: number;
  evidence_count: number;
  last_practiced_at?: string | null;
  predicted_recall_now: number;
  p_exam: number;
  has_history: boolean;
  forgetting_curve: ForgettingCurvePoint[];
  review_due_in_days?: number | null;
};

export type AdaptiveConceptsResponse = {
  subject_id: string;
  subject_code?: string | null;
  subject_name?: string | null;
  exam_date: string;
  assumed_exam_date: boolean;
  horizon_days: number;
  review_threshold: number;
  reliability: AdaptiveReliability;
  weights_confidence: string;
  weights_papers_count: number;
  weights_tagged_items_count: number;
  student_events_count: number;
  concepts: ConceptViewItem[];
};

export type HintQuestionRef = {
  source: 'quiz' | 'exam_practice' | 'daily_task';
  id: string;
};

export type HintRequestPayload = {
  subject_id?: string | null;
  question_ref?: HintQuestionRef;
  concept?: string | null;
  question_id?: string | null;
  question_stem?: string;
  options?: string[] | null;
  level: number;
};

export type HintCitation = {
  document_id?: string | null;
  document_title?: string | null;
  subject_code?: string | null;
  module?: string | null;
  page?: number | null;
  slide?: number | null;
  chunk_id?: string | null;
  chunk_index?: number | null;
  score?: number | null;
};

export type HintResponse = {
  level: number;
  hint: string;
  citations: HintCitation[];
  grounded: boolean;
  reason?: string | null;
  max_level_reached: number;
  max_level_allowed: number;
  leakage_checked: boolean;
  fallback_used: boolean;
};

export type AdaptiveFeaturesResponse = {
  adaptive_plan: boolean;
  mastery_gamification: boolean;
  hint_tutor: boolean;
  concept_targeted_practice: boolean;
};
