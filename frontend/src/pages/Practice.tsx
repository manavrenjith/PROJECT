import { useState, useEffect, useRef } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useApp } from '../store/AppContext';
import { Icon } from '../components/Icons';
import Page from '../components/Page';
import PageHeader from '../components/PageHeader';
import SubjectContext from '../components/SubjectContext';
import Segmented from '../components/Segmented';
import Chip from '../components/Chip';
import ExamPracticeTargetingNotice from '../components/adaptive/ExamPracticeTargetingNotice';
import QuestionSourceBadge from '../components/adaptive/QuestionSourceBadge';
import AskedBeforeBadge from '../components/adaptive/AskedBeforeBadge';
import QuestionTutorControls from '../components/adaptive/QuestionTutorControls';
import { useAdaptiveFeatures } from '../hooks/useAdaptiveFeatures';
import { api, apiCache } from '../services/api';
import {
  EXAM_PRACTICE_QUALITY_ERROR_MESSAGE,
  formatExamPracticeGenerateError,
  isModuleNotesUnavailableError,
  type ModuleNotesUnavailableInfo,
} from '../utils/examPracticeErrors';
import ExamNoNotesState from '../components/ExamNoNotesState';
import AiUnavailableNotice from '../components/AiUnavailableNotice';
import {
  isDevDemoMode,
  getDevDemoData,
  getDevDemoSessionParam,
  getDevDemoPracticeData,
  isDevDemoEmptyState,
  isDevDemoLoadingState,
  isDevDemoErrorState,
} from '../mocks/demoDashboard';
import { getMockExamAvailability } from '../mocks/adaptiveFixtures';
import Skeleton from '../components/Skeleton';
import ErrorState from '../components/ErrorState';
import type {
  Quiz,
  QuizSubmitResult,
  ExamPractice,
  ExamPracticeResult,
  ExamPracticeHistoryItem,
  ExamPracticeAvailability,
  ExamPracticeWeakTopic,
  SubjectProgressItem,
  AcademicSubject,
} from '../types';

type PracticeTab = 'KNOWLEDGE_CHECK' | 'EXAM_PRACTICE' | 'HISTORY';
type ExamPracticeMode = 'PYQ_PRACTICE' | 'SUBJECT_PRACTICE' | 'MODULE_PRACTICE' | 'WEAK_TOPIC_PRACTICE';

type SharedResultRow = {
  question_id: string;
  question_order: number;
  question_text: string;
  student_answer?: string | null;
  correct_answer: string;
  is_correct: boolean;
  score: number;
  earned_points?: number | null;
  possible_points?: number | null;
  explanation?: string | null;
  feedback?: string | null;
  source_document?: string | null;
};

function PracticeResultsView({
  score,
  totalQuestions,
  percentage,
  earnedPoints,
  streakBonus,
  weakTopics,
  results,
  subjectId,
  expandedResultIds,
  onToggleExpand,
  onPracticeWeakTopics,
  onStartAnother,
  onOpenHistory,
}: {
  score: number;
  totalQuestions: number;
  percentage: number;
  earnedPoints: number;
  streakBonus?: number | null;
  weakTopics?: string[] | null;
  results: SharedResultRow[];
  subjectId: string;
  expandedResultIds: Record<string, boolean>;
  onToggleExpand: (id: string) => void;
  onPracticeWeakTopics?: () => void;
  onStartAnother: () => void;
  onOpenHistory: () => void;
}) {
  return (
    <div className="practice-results">
      <div className="practice-results-header">
        <span className="eyebrow">Session complete</span>
        <h2 aria-live="polite">
          {score} of {totalQuestions} correct
        </h2>
        <div className="practice-results-bar">
          <div
            className="practice-results-bar-fill"
            style={{ width: `${Math.min(100, Math.max(0, percentage))}%` }}
          />
        </div>
        <div className="practice-results-chips">
          <Chip>+{earnedPoints} pts</Chip>
          {streakBonus ? <Chip>+{streakBonus} streak bonus</Chip> : null}
        </div>
      </div>

      {weakTopics && weakTopics.length > 0 && (
        <section className="practice-results-section" aria-labelledby="weak-topics-heading">
          <h3 id="weak-topics-heading">Topics to review</h3>
          <div className="practice-weak-chips">
            {weakTopics.map((topic) => (
              <Link
                key={topic}
                to={`/practice?subject=${encodeURIComponent(subjectId)}&topic=${encodeURIComponent(topic)}`}
                className="practice-topic-chip-link"
              >
                <Chip>{topic}</Chip>
              </Link>
            ))}
          </div>
          <p className="practice-weak-note">These are added to your weak topics.</p>
        </section>
      )}

      <section className="practice-results-section" aria-labelledby="review-answers-heading">
        <h3 id="review-answers-heading">Review your answers</h3>
        <div className="practice-review-list">
          {results.map((r) => {
            const isExpanded = Boolean(expandedResultIds[r.question_id]);
            const statusLabel = r.is_correct ? 'Correct' : r.score > 0 ? 'Partial' : 'Incorrect';
            const statusTone = r.is_correct ? 'is-success' : r.score > 0 ? 'is-warning' : 'is-danger';
            const statusIcon = r.is_correct ? 'checkMark' : r.score > 0 ? 'alert' : 'close';
            const ptsText =
              r.earned_points != null && r.possible_points != null
                ? `+${r.earned_points} / ${r.possible_points}`
                : `+${r.score}`;

            return (
              <div key={r.question_id} className="practice-review-item">
                <button
                  type="button"
                  className="practice-review-trigger"
                  aria-expanded={isExpanded}
                  onClick={() => onToggleExpand(r.question_id)}
                >
                  <span className="practice-review-num">{r.question_order}</span>
                  <span className="practice-review-qtext">{r.question_text}</span>
                  <span className={`practice-review-status ${statusTone}`}>
                    <Icon name={statusIcon} size={14} />
                    <span>{statusLabel}</span>
                  </span>
                  <span className="practice-review-pts">{ptsText}</span>
                  <Icon
                    name="chevronDown"
                    size={16}
                    className={`practice-review-chevron${isExpanded ? ' is-open' : ''}`}
                  />
                </button>

                {isExpanded && (
                  <div className="practice-review-body">
                    <div className="practice-review-answers">
                      <div className="practice-review-col">
                        <div className="practice-review-col-label">Your answer</div>
                        <div className="practice-review-col-val">
                          {r.student_answer || 'No answer provided'}
                        </div>
                      </div>
                      <div className="practice-review-col">
                        <div className="practice-review-col-label">Correct answer</div>
                        <div className="practice-review-col-val">{r.correct_answer}</div>
                      </div>
                    </div>

                    {(r.explanation || r.feedback) && (
                      <div className="practice-review-explanation">
                        <div className="practice-review-col-label">Explanation</div>
                        <p>{r.explanation || r.feedback}</p>
                      </div>
                    )}

                    {r.source_document && (
                      <p className="practice-review-source">Source: {r.source_document}</p>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </section>

      <div className="practice-results-actions">
        {weakTopics && weakTopics.length > 0 && onPracticeWeakTopics ? (
          <button type="button" className="primary-btn" onClick={onPracticeWeakTopics}>
            Practice weak topics
          </button>
        ) : (
          <button type="button" className="primary-btn" onClick={onStartAnother}>
            Start another practice
          </button>
        )}
        <Link to="/progress" className="outline-btn">
          View progress
        </Link>
        <button type="button" className="outline-btn" onClick={onOpenHistory}>
          Practice history
        </button>
      </div>
    </div>
  );
}

function formatHistoryMode(mode: string, sourceType?: string | null): string {
  const m = (mode || '').toUpperCase();
  if (m === 'PYQ_PRACTICE' || sourceType === 'PYQ') return 'PYQ practice';
  if (m === 'MODULE_PRACTICE') return 'Module practice';
  if (m === 'WEAK_TOPIC_PRACTICE') return 'Weak topic practice';
  return 'Subject practice';
}

export default function Practice() {
  const { refreshPoints, setPointHistoryOpen, activeSubject, setActiveSubject } = useApp();
  const [searchParams] = useSearchParams();
  const [unlockedBadgeModal, setUnlockedBadgeModal] = useState<any>(null);

  const paramSubjectId = searchParams.get('subjectId') || '';
  const paramMode = searchParams.get('mode') as ExamPracticeMode | null;
  const paramModule = searchParams.get('module') || '';
  const paramTopic = searchParams.get('topic') || '';
  const paramConceptId = searchParams.get('conceptId') || '';

  // Tab State
  const [activeTab, setActiveTab] = useState<PracticeTab>('EXAM_PRACTICE');

  // ==========================================
  // Knowledge Check State (Phase 6C)
  // ==========================================
  const [loadingQuiz, setLoadingQuiz] = useState(true);
  const [generatingQuiz, setGeneratingQuiz] = useState(false);
  const [submittingQuiz, setSubmittingQuiz] = useState(false);
  const [quiz, setQuiz] = useState<Quiz | null>(null);
  const [quizIndex, setQuizIndex] = useState(0);
  const [quizAnswers, setQuizAnswers] = useState<Record<string, string>>({});
  const [quizResult, setQuizResult] = useState<QuizSubmitResult | null>(null);
  const [quizError, setQuizError] = useState<string | null>(null);

  // ==========================================
  // Exam Practice State (Phase 6F)
  // ==========================================
  const cachedAcademic = apiCache.peek<{ items: AcademicSubject[]; total: number }>('academic_subjects_default');
  const initialSubjects: SubjectProgressItem[] = (cachedAcademic?.items || []).map((s) => ({
    subject_id: s.id,
    subject_code: s.code,
    subject_name: s.name,
    semester: s.semester,
    branch: s.branch,
    status: 'ACTIVE' as const,
    topics_studied: 0,
    grounded_activity_count: 0,
    tasks_completed: 0,
    quizzes_completed: 0,
    average_quiz_percentage: null,
    weak_topic_count: 0,
  }));

  const demoPractice =
    import.meta.env.DEV && isDevDemoMode() && getDevDemoSessionParam()
      ? getDevDemoPracticeData(getDevDemoSessionParam())
      : null;
  const demoSubjects =
    import.meta.env.DEV && isDevDemoMode() ? getDevDemoData().subjects : null;

  const [subjects, setSubjects] = useState<SubjectProgressItem[]>(
    demoSubjects || initialSubjects
  );
  const [selectedSubjectId, setSelectedSubjectId] = useState<string>(
    paramSubjectId || activeSubject?.id || (demoSubjects ? demoSubjects[0]?.subject_id : '') || initialSubjects[0]?.subject_id || ''
  );
  const [examMode, setExamMode] = useState<ExamPracticeMode>(
    paramMode && ['PYQ_PRACTICE', 'SUBJECT_PRACTICE', 'MODULE_PRACTICE', 'WEAK_TOPIC_PRACTICE'].includes(paramMode)
      ? paramMode
      : 'SUBJECT_PRACTICE'
  );
  const [selectedModule, setSelectedModule] = useState<string>(paramModule || 'Module 1');
  const [selectedWeakTopic, setSelectedWeakTopic] = useState<string>('');
  const [targetConceptId, setTargetConceptId] = useState<string>(paramConceptId);
  const [targetConceptName, setTargetConceptName] = useState<string>(paramTopic);
  const [selectedYear, setSelectedYear] = useState<number | undefined>(undefined);
  const [questionCount, setQuestionCount] = useState<number>(10);

  const adaptiveFeatures = useAdaptiveFeatures({
    subjectId: selectedSubjectId || undefined,
    probeRead: true,
    probeHint: true,
  });
  const telemetryEnabled =
    adaptiveFeatures.hint || adaptiveFeatures.mastery || adaptiveFeatures.plan || adaptiveFeatures.concepts;

  // Per-question telemetry state (confidence 1..5, max hint level used, client response_ms)
  const [quizConfidence, setQuizConfidence] = useState<Record<string, number | undefined>>({});
  const [quizHintsUsed, setQuizHintsUsed] = useState<Record<string, number>>({});
  const quizElapsedMs = useRef<Record<string, number>>({});
  const quizActiveTimer = useRef<{ qId: string; startedAt: number } | null>(null);

  const [examConfidence, setExamConfidence] = useState<Record<string, number | undefined>>({});
  const [examHintsUsed, setExamHintsUsed] = useState<Record<string, number>>({});
  const examElapsedMs = useRef<Record<string, number>>({});
  const examActiveTimer = useRef<{ qId: string; startedAt: number } | null>(null);

  const [availability, setAvailability] = useState<ExamPracticeAvailability | null>(() => {
    if (import.meta.env.DEV && isDevDemoMode()) {
      const avail = getMockExamAvailability(
        paramSubjectId || activeSubject?.id || (demoSubjects ? demoSubjects[0]?.subject_id : '') || ''
      );
      if (typeof window !== 'undefined' && new URLSearchParams(window.location.search).get('has_pyqs') === '0') {
        return { ...avail, has_pyqs: false, available_years: [] };
      }
      return avail;
    }
    return null;
  });
  const [loadingAvailability, setLoadingAvailability] = useState(false);
  const [weakTopics, setWeakTopics] = useState<ExamPracticeWeakTopic[]>([]);
  const [loadingWeakTopics, setLoadingWeakTopics] = useState(false);

  // Active Session & Result
  const [generatingExam, setGeneratingExam] = useState(false);
  const [submittingExam, setSubmittingExam] = useState(false);
  const [examPractice, setExamPractice] = useState<ExamPractice | null>(
    demoPractice?.examPractice || null
  );
  const [examIndex, setExamIndex] = useState(0);
  const [examAnswers, setExamAnswers] = useState<Record<string, string>>({});
  const [examResult, setExamResult] = useState<ExamPracticeResult | null>(
    demoPractice?.examResult || null
  );
  const [examError, setExamError] = useState<string | null>(null);
  const [noNotesInfo, setNoNotesInfo] = useState<ModuleNotesUnavailableInfo | null>(() => {
    if (import.meta.env.DEV && isDevDemoMode() && typeof window !== 'undefined') {
      const sp = new URLSearchParams(window.location.search);
      if (sp.get('no_notes') === '1') {
        return {
          module: 'Module 4',
          message: 'No notes have been loaded for Module 4 of this subject yet.',
        };
      }
    }
    return null;
  });
  const [aiUnavailableError, setAiUnavailableError] = useState<string | null>(() => {
    if (import.meta.env.DEV && isDevDemoMode() && typeof window !== 'undefined') {
      const sp = new URLSearchParams(window.location.search);
      if (sp.get('ai_error') === '1') {
        return EXAM_PRACTICE_QUALITY_ERROR_MESSAGE;
      }
    }
    return null;
  });
  const [confirmUnanswered, setConfirmUnanswered] = useState(false);
  const [confirmQuizUnanswered, setConfirmQuizUnanswered] = useState(false);
  const [expandedResultIds, setExpandedResultIds] = useState<Record<string, boolean>>(() => {
    const initial: Record<string, boolean> = {};
    if (demoPractice?.examResult?.results) {
      demoPractice.examResult.results.forEach((r) => {
        initial[r.question_id] = !r.is_correct;
      });
    }
    return initial;
  });

  // History Feed
  const demoHistoryLoading = import.meta.env.DEV && isDevDemoLoadingState();
  const demoHistoryError = import.meta.env.DEV && isDevDemoErrorState();
  const demoHistoryEmpty = import.meta.env.DEV && isDevDemoEmptyState();
  const [historyItems, setHistoryItems] = useState<ExamPracticeHistoryItem[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(demoHistoryLoading);
  const [historyError, setHistoryError] = useState<string | null>(
    demoHistoryError ? "Couldn't load practice history." : null
  );

  // Background answer staging deduplication caches
  const stagedExamKeys = useRef<Set<string>>(new Set());
  const stagedQuizKeys = useRef<Set<string>>(new Set());

  const handleStageExamAnswer = (questionId: string, answer: string) => {
    if (!examPractice || !answer) return;
    const key = `${examPractice.id}:${questionId}:${answer}`;
    if (stagedExamKeys.current.has(key)) return;
    stagedExamKeys.current.add(key);
    api.examPractice.stageAnswer(examPractice.id, questionId, answer).catch(() => {
      // Background staging error ignored; fallback to submit evaluation
    });
  };

  const handleStageQuizAnswer = (questionId: string, answer: string) => {
    if (!quiz || !answer) return;
    const key = `${quiz.id}:${questionId}:${answer}`;
    if (stagedQuizKeys.current.has(key)) return;
    stagedQuizKeys.current.add(key);
    api.quizzes.stageAnswer(quiz.id, questionId, answer).catch(() => {
      // Background staging error ignored; fallback to submit evaluation
    });
  };

  // ------------------------------------------
  // Lifecycle & Initial Data
  // ------------------------------------------
  useEffect(() => {
    loadSubjects();
  }, []);

  useEffect(() => {
    if (activeSubject?.id && subjects.some((s) => s.subject_id === activeSubject.id)) {
      setSelectedSubjectId(activeSubject.id);
    }
  }, [activeSubject?.id, subjects]);

  useEffect(() => {
    if (selectedSubjectId) {
      loadSubjectAvailability(selectedSubjectId);
      if (examMode === 'WEAK_TOPIC_PRACTICE') {
        loadSubjectWeakTopics(selectedSubjectId);
      }
    }
  }, [selectedSubjectId, examMode]);

  useEffect(() => {
    if (activeTab === 'KNOWLEDGE_CHECK' && !quiz) {
      loadTodayQuiz();
    } else if (activeTab === 'HISTORY') {
      loadExamHistory();
    }
  }, [activeTab]);

  // ------------------------------------------
  // Knowledge Check Actions
  // ------------------------------------------
  async function loadTodayQuiz() {
    setLoadingQuiz(true);
    setQuizError(null);
    try {
      const q = await api.quizzes.getToday();
      setQuiz(q);
      setQuizIndex(0);
      setQuizAnswers({});
      setQuizResult(null);
    } catch {
      setQuiz(null);
    } finally {
      setLoadingQuiz(false);
    }
  }

  async function handleGenerateQuiz() {
    setGeneratingQuiz(true);
    setQuizError(null);
    try {
      const res = await api.quizzes.generate();
      if (res.quiz) {
        setQuiz(res.quiz);
        setQuizIndex(0);
        setQuizAnswers({});
        setQuizConfidence({});
        setQuizHintsUsed({});
        quizElapsedMs.current = {};
        setQuizResult(null);
      } else {
        setQuizError(res.message || 'Sufficient KTU academic material is not available yet.');
      }
    } catch (err: any) {
      setQuizError(err?.message || 'Failed to generate knowledge check.');
    } finally {
      setGeneratingQuiz(false);
    }
  }

  async function handleSubmitQuiz() {
    if (!quiz) return;
    setSubmittingQuiz(true);
    setQuizError(null);
    if (quizActiveTimer.current) {
      const cur = quizActiveTimer.current;
      quizElapsedMs.current[cur.qId] = (quizElapsedMs.current[cur.qId] || 0) + (Date.now() - cur.startedAt);
      quizActiveTimer.current = null;
    }
    try {
      const payload = quiz.questions.map((q) => {
        const base: { question_id: string; answer: string; confidence?: number; hints_used?: number; response_ms?: number } = {
          question_id: q.id,
          answer: quizAnswers[q.id] || '',
        };
        if (telemetryEnabled) {
          if (quizConfidence[q.id] !== undefined) base.confidence = quizConfidence[q.id];
          if (quizHintsUsed[q.id] !== undefined) base.hints_used = quizHintsUsed[q.id];
          if (quizElapsedMs.current[q.id] !== undefined) base.response_ms = Math.max(0, Math.round(quizElapsedMs.current[q.id]));
        }
        return base;
      });
      const submitRes = await api.quizzes.submit(quiz.id, payload);
      const nextExpanded: Record<string, boolean> = {};
      submitRes.results.forEach((r) => {
        nextExpanded[r.question_id] = !r.is_correct;
      });
      setExpandedResultIds((prev) => ({ ...prev, ...nextExpanded }));
      setConfirmQuizUnanswered(false);
      setQuizResult(submitRes);
      refreshPoints();
      if ((submitRes as any)?.newly_unlocked_badges && (submitRes as any).newly_unlocked_badges.length > 0) {
        setUnlockedBadgeModal((submitRes as any).newly_unlocked_badges[0]);
      }
    } catch (err: any) {
      setQuizError(err?.message || 'Failed to submit knowledge check.');
    } finally {
      setSubmittingQuiz(false);
    }
  }

  // ------------------------------------------
  // Exam Practice Actions
  // ------------------------------------------
  async function loadSubjects() {
    try {
      // 1. Fetch core subjects immediately for fast dropdown rendering
      const acadRes = await api.academic.getSubjects();
      if (acadRes?.items && acadRes.items.length > 0) {
        const mapped: SubjectProgressItem[] = acadRes.items.map((s) => ({
          subject_id: s.id,
          subject_code: s.code,
          subject_name: s.name,
          semester: s.semester,
          branch: s.branch,
          status: 'ACTIVE' as const,
          topics_studied: 0,
          grounded_activity_count: 0,
          tasks_completed: 0,
          quizzes_completed: 0,
          average_quiz_percentage: null,
          weak_topic_count: 0,
        }));
        setSubjects(mapped);
        if (!selectedSubjectId && mapped[0]?.subject_id) {
          setSelectedSubjectId(mapped[0].subject_id);
        }
      }
    } catch (err) {
      console.warn('Could not load subjects for exam practice:', err);
    }
  }

  async function loadSubjectAvailability(subjectId: string) {
    if (import.meta.env.DEV && isDevDemoMode()) {
      const avail = getMockExamAvailability(subjectId);
      const noPyqs = typeof window !== 'undefined' && new URLSearchParams(window.location.search).get('has_pyqs') === '0';
      const resolved = noPyqs ? { ...avail, has_pyqs: false, available_years: [] } : avail;
      setAvailability(resolved);
      if (resolved.available_years.length > 0) {
        setSelectedYear(resolved.available_years[0]);
      } else {
        setSelectedYear(undefined);
      }
      return;
    }
    setLoadingAvailability(true);
    try {
      const avail = await api.examPractice.available(subjectId);
      setAvailability(avail);
      if (avail.available_years && avail.available_years.length > 0) {
        setSelectedYear(avail.available_years[0]);
      } else {
        setSelectedYear(undefined);
      }
    } catch {
      setAvailability(null);
    } finally {
      setLoadingAvailability(false);
    }
  }

  async function loadSubjectWeakTopics(subjectId: string) {
    setLoadingWeakTopics(true);
    try {
      const wtRes = await api.examPractice.weakTopics(subjectId);
      setWeakTopics(wtRes.items || []);
      if (wtRes.items && wtRes.items.length > 0) {
        setSelectedWeakTopic(wtRes.items[0].topic);
      } else {
        setSelectedWeakTopic('');
      }
    } catch {
      setWeakTopics([]);
    } finally {
      setLoadingWeakTopics(false);
    }
  }

  async function handleGenerateExam() {
    if (!selectedSubjectId) {
      setExamError('Please select a KTU subject.');
      return;
    }

    if (examMode === 'PYQ_PRACTICE' && (!availability?.has_pyqs || availability.available_years.length === 0)) {
      setExamError('No verified previous-year question papers are available for this subject yet.');
      return;
    }

    if (examMode === 'WEAK_TOPIC_PRACTICE' && !selectedWeakTopic) {
      setExamError('No weak topic is available for this subject yet.');
      return;
    }

    setGeneratingExam(true);
    setExamError(null);
    setNoNotesInfo(null);
    setAiUnavailableError(null);
    try {
      const practice = await api.examPractice.generate({
        subject_id: selectedSubjectId,
        mode: examMode,
        module: examMode === 'MODULE_PRACTICE' ? selectedModule : undefined,
        topic: examMode === 'WEAK_TOPIC_PRACTICE' ? selectedWeakTopic : undefined,
        question_count: questionCount,
        year: examMode === 'PYQ_PRACTICE' ? selectedYear : undefined,
        concept_id:
          adaptiveFeatures.conceptTargetedPractice && targetConceptId
            ? targetConceptId
            : undefined,
      });

      setExamPractice(practice);
      setExamIndex(0);
      setExamAnswers({});
      setExamConfidence({});
      setExamHintsUsed({});
      examElapsedMs.current = {};
      setExamResult(null);
    } catch (err: unknown) {
      const noNotes = isModuleNotesUnavailableError(err);
      if (noNotes) {
        setNoNotesInfo(noNotes);
      } else {
        setAiUnavailableError(formatExamPracticeGenerateError(err));
      }
    } finally {
      setGeneratingExam(false);
    }
  }

  async function handleSubmitExam() {
    if (!examPractice) return;
    setSubmittingExam(true);
    setExamError(null);
    if (examActiveTimer.current) {
      const cur = examActiveTimer.current;
      examElapsedMs.current[cur.qId] = (examElapsedMs.current[cur.qId] || 0) + (Date.now() - cur.startedAt);
      examActiveTimer.current = null;
    }
    try {
      const payload = examPractice.questions.map((q) => {
        const base: { question_id: string; answer: string; confidence?: number; hints_used?: number; response_ms?: number } = {
          question_id: q.id,
          answer: examAnswers[q.id] || '',
        };
        if (telemetryEnabled) {
          if (examConfidence[q.id] !== undefined) base.confidence = examConfidence[q.id];
          if (examHintsUsed[q.id] !== undefined) base.hints_used = examHintsUsed[q.id];
          if (examElapsedMs.current[q.id] !== undefined) base.response_ms = Math.max(0, Math.round(examElapsedMs.current[q.id]));
        }
        return base;
      });
      const submitRes = await api.examPractice.submit(examPractice.id, payload);
      const nextExpanded: Record<string, boolean> = {};
      submitRes.results.forEach((r) => {
        nextExpanded[r.question_id] = !r.is_correct;
      });
      setExpandedResultIds(nextExpanded);
      setConfirmUnanswered(false);
      setExamResult(submitRes);
      refreshPoints();
      if (submitRes.newly_unlocked_badges && submitRes.newly_unlocked_badges.length > 0) {
        setUnlockedBadgeModal(submitRes.newly_unlocked_badges[0]);
      }
    } catch (err: any) {
      setExamError(err?.message || 'Failed to submit exam practice answers.');
    } finally {
      setSubmittingExam(false);
    }
  }

  async function loadExamHistory() {
    if (demoHistoryLoading) {
      setLoadingHistory(true);
      setHistoryError(null);
      return;
    }
    if (demoHistoryError) {
      setLoadingHistory(false);
      setHistoryError("Couldn't load practice history.");
      return;
    }
    if (demoHistoryEmpty) {
      setLoadingHistory(false);
      setHistoryError(null);
      setHistoryItems([]);
      return;
    }
    setLoadingHistory(true);
    setHistoryError(null);
    try {
      const hist = await api.examPractice.history(20, 0);
      setHistoryItems(hist.items || []);
    } catch {
      setHistoryError("Couldn't load practice history.");
      setHistoryItems([]);
    } finally {
      setLoadingHistory(false);
    }
  }

  function handleResetExamPractice() {
    setExamPractice(null);
    setExamIndex(0);
    setExamAnswers({});
    setExamResult(null);
    setExamError(null);
    setConfirmUnanswered(false);
    setExpandedResultIds({});
  }

  const currentExamQuestion = examPractice?.questions && examPractice.questions.length > examIndex
    ? examPractice.questions[examIndex]
    : null;
  const examAnsweredCount = Object.values(examAnswers).filter((a) => a && a.trim().length > 0).length;

  const currentQuizQuestion = quiz?.questions && quiz.questions.length > quizIndex
    ? quiz.questions[quizIndex]
    : null;
  const quizAnsweredCount = Object.values(quizAnswers).filter((a) => a && a.trim().length > 0).length;

  useEffect(() => {
    const now = Date.now();
    if (examActiveTimer.current) {
      const prev = examActiveTimer.current;
      examElapsedMs.current[prev.qId] = (examElapsedMs.current[prev.qId] || 0) + (now - prev.startedAt);
      examActiveTimer.current = null;
    }
    if (currentExamQuestion && !examResult) {
      examActiveTimer.current = { qId: currentExamQuestion.id, startedAt: now };
    }
  }, [currentExamQuestion?.id, examResult]);

  useEffect(() => {
    setConfirmUnanswered(false);
  }, [examIndex, examAnsweredCount]);

  useEffect(() => {
    setConfirmQuizUnanswered(false);
  }, [quizIndex, quizAnsweredCount]);

  useEffect(() => {
    const isExamActive = activeTab === 'EXAM_PRACTICE' && examPractice && !examResult && currentExamQuestion;
    const isQuizActive = activeTab === 'KNOWLEDGE_CHECK' && quiz && quiz.status !== 'COMPLETED' && !quizResult && currentQuizQuestion;
    if (!isExamActive && !isQuizActive) return;

    const q = isExamActive ? currentExamQuestion! : currentQuizQuestion!;
    const opts =
      q.question_type === 'TRUE_FALSE'
        ? ['True', 'False']
        : q.options && q.options.length > 0
          ? q.options
          : [];
    if (opts.length === 0) return;

    const handleKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (
        target &&
        ((target.tagName === 'INPUT' && (target as HTMLInputElement).type !== 'radio') ||
          target.tagName === 'TEXTAREA' ||
          target.tagName === 'SELECT' ||
          target.isContentEditable)
      ) {
        return;
      }
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const key = e.key.toUpperCase();
      let idx = -1;
      if (key >= '1' && key <= '4') idx = Number(key) - 1;
      else if (key >= 'A' && key <= 'D') idx = key.charCodeAt(0) - 65;
      if (idx >= 0 && idx < opts.length) {
        const chosen = opts[idx];
        if (isExamActive) {
          setExamAnswers((prev) => ({ ...prev, [q.id]: chosen }));
          handleStageExamAnswer(q.id, chosen);
        } else {
          setQuizAnswers((prev) => ({ ...prev, [q.id]: chosen }));
          handleStageQuizAnswer(q.id, chosen);
        }
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [activeTab, examPractice, examResult, currentExamQuestion?.id, quiz, quizResult, currentQuizQuestion?.id]);

  useEffect(() => {
    const now = Date.now();
    if (quizActiveTimer.current) {
      const prev = quizActiveTimer.current;
      quizElapsedMs.current[prev.qId] = (quizElapsedMs.current[prev.qId] || 0) + (now - prev.startedAt);
      quizActiveTimer.current = null;
    }
    if (currentQuizQuestion && !quizResult) {
      quizActiveTimer.current = { qId: currentQuizQuestion.id, startedAt: now };
    }
  }, [currentQuizQuestion?.id, quizResult]);

  return (
    <Page>
      <PageHeader
        title="Practice"
        description="Questions from KTU papers and your syllabus."
        actions={
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
            <SubjectContext
              subjects={subjects.map((s) => ({
                id: s.subject_id,
                code: s.subject_code,
                name: s.subject_name,
              }))}
              onChange={(sub) => {
                setActiveSubject(sub);
                if (sub) setSelectedSubjectId(sub.id);
              }}
            />
            <button
              type="button"
              onClick={() => setPointHistoryOpen(true)}
              className="outline-btn"
              style={{ whiteSpace: 'nowrap' }}
            >
              Point history
            </button>
            <Link to="/leaderboard" className="outline-btn" style={{ whiteSpace: 'nowrap' }}>
              Leaderboard
            </Link>
          </div>
        }
      />

      <div>
        <Segmented
          ariaLabel="Practice sections"
          value={activeTab}
          onChange={setActiveTab}
          options={[
            { value: 'EXAM_PRACTICE', label: 'Exam practice' },
            { value: 'KNOWLEDGE_CHECK', label: 'Knowledge check' },
            { value: 'HISTORY', label: 'History' },
          ]}
        />
      </div>

      {activeTab === 'EXAM_PRACTICE' && (
        <ExamPracticeTargetingNotice
          conceptName={examPractice?.topic || targetConceptName}
          conceptTargeting={examPractice?.concept_targeting}
          isConceptTargetedEnabled={adaptiveFeatures.conceptTargetedPractice}
          hasConceptId={Boolean(targetConceptId)}
        />
      )}

      {/* ========================================================================= */}
      {/* TAB 1: EXAM PRACTICE                                                      */}
      {/* ========================================================================= */}
      {activeTab === 'EXAM_PRACTICE' && (
        <div className="practice-start-wrap">
          <section
            className="quiz-card"
            style={
              !examPractice || examResult
                ? {
                  background: 'var(--surface)',
                  border: '1px solid var(--line)',
                  borderRadius: 'var(--radius)',
                  padding: 24,
                }
                : undefined
            }
          >
            {/* Case A: Active Exam Practice Session in Progress */}
            {examPractice && !examResult ? (
              currentExamQuestion ? (
                <>
                  <div className="practice-q-header">
                    <span>
                      Question {examIndex + 1} of {examPractice.questions.length}
                    </span>
                    <div className="practice-q-header-meta">
                      {currentExamQuestion.possible_points != null && (
                        <span>{currentExamQuestion.possible_points} pts</span>
                      )}
                      <span className="practice-q-time">
                        <Icon name="clock" size={14} /> ~{examPractice.estimated_minutes || 15} min total
                      </span>
                    </div>
                  </div>

                  <div className="practice-progress-track">
                    <div
                      className="practice-progress-fill"
                      style={{ width: `${((examIndex + 1) / examPractice.questions.length) * 100}%` }}
                    />
                  </div>

                  <div className="practice-q-meta-row">
                    <span className="practice-q-meta-text">
                      {[
                        examPractice.subject_code,
                        currentExamQuestion.module || examPractice.module,
                        examMode === 'PYQ_PRACTICE'
                          ? 'PYQ practice'
                          : examMode === 'WEAK_TOPIC_PRACTICE'
                            ? 'Weak topic practice'
                            : 'Exam practice',
                      ]
                        .filter(Boolean)
                        .join(' · ')}
                    </span>

                    <div className="quiz-badge-wrap">
                      <QuestionSourceBadge
                        questionSource={currentExamQuestion.question_source}
                        sessionSource={examPractice.question_source}
                      />
                      <AskedBeforeBadge
                        appearedCount={
                          (currentExamQuestion as { appeared_in_papers?: number }).appeared_in_papers ??
                          (import.meta.env.DEV && isDevDemoMode() && typeof window !== 'undefined' && new URLSearchParams(window.location.search).get('asked_before') === '1'
                            ? 3
                            : undefined)
                        }
                        totalPapersCount={
                          (currentExamQuestion as { total_papers?: number }).total_papers ??
                          (import.meta.env.DEV && isDevDemoMode() && typeof window !== 'undefined' && new URLSearchParams(window.location.search).get('asked_before') === '1'
                            ? 5
                            : undefined)
                        }
                      />
                      {currentExamQuestion.source_type === 'PYQ' ? (
                        <Chip>
                          <Icon name="file" size={12} /> KTU PYQ{' '}
                          {currentExamQuestion.exam_year ? currentExamQuestion.exam_year : ''}
                        </Chip>
                      ) : currentExamQuestion.question_source === 'bank' ? null : (
                        <Chip>AI Generated</Chip>
                      )}
                    </div>
                  </div>

                  <h2 className="practice-question-text">{currentExamQuestion.question_text}</h2>

                  {/* MCQ & True / False */}
                  {(currentExamQuestion.question_type === 'MCQ' ||
                    currentExamQuestion.question_type === 'TRUE_FALSE') && (
                    <div
                      className="practice-mcq-list"
                      role="radiogroup"
                      aria-label={`Question ${examIndex + 1} options`}
                    >
                      {(currentExamQuestion.question_type === 'MCQ'
                        ? currentExamQuestion.options || []
                        : ['True', 'False']
                      ).map((opt, i) => {
                        const letter = String.fromCharCode(65 + i);
                        const isSelected =
                          currentExamQuestion.question_type === 'TRUE_FALSE'
                            ? examAnswers[currentExamQuestion.id]?.toLowerCase() === opt.toLowerCase()
                            : examAnswers[currentExamQuestion.id] === opt;
                        return (
                          <label
                            key={opt}
                            className={`practice-mcq-option${isSelected ? ' is-selected' : ''}`}
                          >
                            <input
                              type="radio"
                              name={`exam-q-${currentExamQuestion.id}`}
                              value={opt}
                              aria-label={`${letter}: ${opt}`}
                              checked={isSelected}
                              onChange={() => {
                                setExamAnswers((prev) => ({ ...prev, [currentExamQuestion.id]: opt }));
                                handleStageExamAnswer(currentExamQuestion.id, opt);
                              }}
                            />
                            <span className="practice-mcq-key" aria-hidden="true">
                              {letter}
                            </span>
                            <span className="practice-mcq-label">{opt}</span>
                          </label>
                        );
                      })}
                    </div>
                  )}

                  {/* Short Answer / Numerical */}
                  {(currentExamQuestion.question_type === 'SHORT_ANSWER' ||
                    currentExamQuestion.question_type !== 'MCQ' &&
                      currentExamQuestion.question_type !== 'TRUE_FALSE') && (
                    <div className="practice-short-answer">
                      <label htmlFor={`short-answer-${currentExamQuestion.id}`} className="practice-answer-label">
                        Your answer
                      </label>
                      <textarea
                        id={`short-answer-${currentExamQuestion.id}`}
                        className="practice-textarea"
                        placeholder="Type your exam response here (evaluated against KTU marking keys)..."
                        value={examAnswers[currentExamQuestion.id] || ''}
                        onChange={(e) =>
                          setExamAnswers((prev) => ({
                            ...prev,
                            [currentExamQuestion.id]: e.target.value,
                          }))
                        }
                        onBlur={(e) => handleStageExamAnswer(currentExamQuestion.id, e.target.value)}
                        rows={4}
                      />
                    </div>
                  )}

                  {currentExamQuestion && (
                    <QuestionTutorControls
                      key={currentExamQuestion.id}
                      questionId={currentExamQuestion.id}
                      source="exam_practice"
                      subjectId={examPractice.subject_id || selectedSubjectId}
                      concept={currentExamQuestion.topic || examPractice.topic}
                      showHintButton={adaptiveFeatures.hint}
                      showConfidenceInput={adaptiveFeatures.mastery || adaptiveFeatures.plan}
                      confidence={examConfidence[currentExamQuestion.id]}
                      onConfidenceChange={(val) =>
                        setExamConfidence((prev) => ({ ...prev, [currentExamQuestion.id]: val }))
                      }
                      maxHintLevelUsed={examHintsUsed[currentExamQuestion.id] || 0}
                      onMaxHintLevelChange={(lvl) =>
                        setExamHintsUsed((prev) => ({ ...prev, [currentExamQuestion.id]: lvl }))
                      }
                      disabled={submittingExam}
                    />
                  )}

                  {examError && (
                    <div className="error-banner" role="alert" style={{ marginTop: 16 }}>
                      <Icon name="alert" size={18} />
                      <span>{examError}</span>
                    </div>
                  )}

                  {confirmUnanswered && (
                    <p className="practice-confirm-note" role="status">
                      You've answered {examAnsweredCount} of {examPractice.questions.length}. Submit anyway?
                    </p>
                  )}

                  <div className="practice-q-footer">
                    <button
                      type="button"
                      className="outline-btn practice-prev-btn"
                      disabled={examIndex === 0}
                      onClick={() => setExamIndex((i) => Math.max(0, i - 1))}
                    >
                      <Icon name="chevronLeft" size={15} />
                      <span>Previous</span>
                    </button>

                    {!confirmUnanswered && (
                      <span className="practice-q-answered">
                        {examAnsweredCount} of {examPractice.questions.length} answered
                      </span>
                    )}

                    {examIndex < examPractice.questions.length - 1 ? (
                      <button
                        type="button"
                        className="primary-btn practice-next-btn"
                        onClick={() => setExamIndex((i) => Math.min(examPractice.questions.length - 1, i + 1))}
                      >
                        Next <Icon name="chevronRight" size={15} />
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="primary-btn practice-next-btn"
                        disabled={submittingExam}
                        onClick={() => {
                          if (
                            examAnsweredCount < examPractice.questions.length &&
                            !confirmUnanswered
                          ) {
                            setConfirmUnanswered(true);
                            return;
                          }
                          handleSubmitExam();
                        }}
                      >
                        {submittingExam
                          ? 'Evaluating…'
                          : confirmUnanswered
                            ? 'Confirm submit'
                            : 'Submit answers'}
                      </button>
                    )}
                  </div>
                </>
              ) : null
            ) : examResult ? (
              /* Case B: Exam Practice Result Screen */
              <PracticeResultsView
                score={examResult.score}
                totalQuestions={examResult.total_questions}
                percentage={examResult.percentage}
                earnedPoints={examResult.earned_points ?? 0}
                streakBonus={examResult.streak_bonus}
                weakTopics={examResult.weak_topics}
                results={examResult.results}
                subjectId={examPractice?.subject_id || selectedSubjectId}
                expandedResultIds={expandedResultIds}
                onToggleExpand={(qid) =>
                  setExpandedResultIds((prev) => ({ ...prev, [qid]: !prev[qid] }))
                }
                onPracticeWeakTopics={() => {
                  setExamMode('WEAK_TOPIC_PRACTICE');
                  handleResetExamPractice();
                }}
                onStartAnother={handleResetExamPractice}
                onOpenHistory={() => setActiveTab('HISTORY')}
              />
            ) : (
              /* Case C: Exam Practice Configuration & Start Form */
              noNotesInfo ? (
                <ExamNoNotesState
                  moduleLabel={noNotesInfo.module || selectedModule}
                  message={noNotesInfo.message}
                  hasPyqs={Boolean(availability?.has_pyqs)}
                  onPickAnotherModule={() => {
                    setNoNotesInfo(null);
                    setExamMode('MODULE_PRACTICE');
                  }}
                  onUsePyqs={() => {
                    setNoNotesInfo(null);
                    setExamMode('PYQ_PRACTICE');
                  }}
                />
              ) : (
              <div>
                <h3 style={{ margin: '0 0 18px', fontSize: 20 }}>Set up a session</h3>

                {aiUnavailableError && (
                  <AiUnavailableNotice
                    message={aiUnavailableError}
                    retrying={generatingExam}
                    onTryAgain={() => {
                      handleGenerateExam();
                    }}
                  />
                )}

                {examError && (
                  <div
                    className="explanation"
                    style={{
                      marginBottom: '18px',
                      borderColor: 'var(--danger)',
                      background: 'var(--danger-subtle)',
                      textAlign: 'left',
                    }}
                  >
                    <b style={{ color: 'var(--danger)' }}>Notice</b>
                    <p>{examError}</p>
                  </div>
                )}

                {/* Form Row 1: Subject Selection */}
                <div style={{ marginBottom: '18px' }}>
                  <label htmlFor="practice-subject-select" style={{ display: 'block', fontSize: 13, fontWeight: 600, marginBottom: 6 }}>
                    Subject
                  </label>
                  <select
                    id="practice-subject-select"
                    value={selectedSubjectId}
                    onChange={(e) => {
                      const nextId = e.target.value;
                      setSelectedSubjectId(nextId);
                      const matched = subjects.find((s) => s.subject_id === nextId);
                      if (matched) {
                        setActiveSubject({
                          id: matched.subject_id,
                          code: matched.subject_code,
                          name: matched.subject_name,
                        });
                      }
                      setTargetConceptId('');
                      setTargetConceptName('');
                    }}
                    style={{ width: '100%' }}
                  >
                    <option value="" disabled>
                      Choose a subject
                    </option>
                    {subjects.map((s) => (
                      <option key={s.subject_id} value={s.subject_id}>
                        {s.subject_code} — {s.subject_name}
                      </option>
                    ))}
                  </select>
                </div>

                {/* Form Row 2: Practice Type / Mode Selector */}
                <div style={{ marginBottom: '20px' }}>
                  <label style={{ display: 'block', fontSize: '12px', fontWeight: 600, marginBottom: '8px' }}>
                    Practice Type
                  </label>
                  <div className="practice-mode-grid">
                    {[
                      {
                        mode: 'PYQ_PRACTICE' as const,
                        label: 'Previous Year Questions',
                        desc: 'Verified KTU exam papers',
                        icon: 'file',
                      },
                      {
                        mode: 'SUBJECT_PRACTICE' as const,
                        label: 'Subject Practice',
                        desc: 'Full course syllabus grounding',
                        icon: 'target',
                      },
                      {
                        mode: 'MODULE_PRACTICE' as const,
                        label: 'Module Practice',
                        desc: 'Restricted to a specific module',
                        icon: 'layers',
                      },
                      {
                        mode: 'WEAK_TOPIC_PRACTICE' as const,
                        label: 'Weak Topic Practice',
                        desc: 'Targeted assessment review',
                        icon: 'target',
                      },
                    ].map((item) => {
                      const isSelected = examMode === item.mode;
                      return (
                        <button
                          key={item.mode}
                          type="button"
                          role="radio"
                          aria-checked={isSelected}
                          onClick={() => setExamMode(item.mode)}
                          className={`practice-mode-card${isSelected ? ' is-selected' : ''}`}
                        >
                          <div
                            className="practice-mode-radio"
                            style={{
                              borderColor: isSelected ? 'var(--accent)' : 'var(--muted)',
                            }}
                          >
                            {isSelected && <div className="practice-mode-radio-dot" />}
                          </div>
                          <div className="practice-mode-text">
                            <strong className="practice-mode-title">{item.label}</strong>
                            <small className="practice-mode-desc">{item.desc}</small>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </div>

                {/* Conditional Sub-controls based on Selected Mode */}
                {/* 1. PYQ Mode Sub-controls */}
                {examMode === 'PYQ_PRACTICE' && (
                  <div
                    style={{
                      marginBottom: '20px',
                      padding: '16px',
                      borderRadius: '14px',
                      background: 'var(--panel2)',
                      border: '1px solid var(--line)',
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '8px' }}>
                      <Icon name="file" size={16} />
                      <strong style={{ fontSize: '13px' }}>Verified KTU Question Papers</strong>
                    </div>

                    {loadingAvailability ? (
                      <p style={{ fontSize: '12px', color: 'var(--muted)' }}>Checking verified PYQ documents...</p>
                    ) : availability?.has_pyqs && availability.available_years.length > 0 ? (
                      <>
                        <p style={{ fontSize: '12px', color: 'var(--muted)', margin: '0 0 10px' }}>
                          Verified previous-year question papers found for {availability.subject_code}:
                        </p>
                        <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
                          {availability.available_years.map((yr) => (
                            <button
                              key={yr}
                              type="button"
                              onClick={() => setSelectedYear(yr)}
                              style={{
                                padding: '6px 12px',
                                borderRadius: '8px',
                                background: selectedYear === yr ? 'var(--green-subtle)' : 'var(--panel3)',
                                border: `1px solid ${selectedYear === yr ? 'var(--success)' : 'var(--line)'}`,
                                color: selectedYear === yr ? 'var(--success)' : 'var(--text)',
                                fontSize: '12px',
                                fontWeight: 600,
                                cursor: 'pointer',
                              }}
                            >
                              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                                <Icon name="checkMark" size={12} /> {yr}
                              </span>
                            </button>
                          ))}
                        </div>
                      </>
                    ) : (
                      <div style={{ color: 'var(--muted)', fontSize: '12px', lineHeight: '1.5' }}>
                        No verified previous-year question papers are available for this subject yet.
                        <div style={{ marginTop: '8px' }}>
                          <button
                            type="button"
                            className="outline-btn"
                            onClick={() => setExamMode('SUBJECT_PRACTICE')}
                            style={{ fontSize: '11px', padding: '6px 10px' }}
                          >
                            Switch to AI-Generated Subject Practice →
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {/* 2. Module Mode Sub-controls */}
                {examMode === 'MODULE_PRACTICE' && (
                  <div style={{ marginBottom: '20px' }}>
                    <label style={{ display: 'block', fontSize: '12px', fontWeight: 600, marginBottom: '6px' }}>
                      Target Module
                    </label>
                    <select
                      value={selectedModule}
                      onChange={(e) => setSelectedModule(e.target.value)}
                      style={{
                        width: '100%',
                        background: 'var(--panel3)',
                        border: '1px solid var(--line)',
                        color: 'var(--text)',
                        padding: '12px 14px',
                        borderRadius: '12px',
                        fontSize: '13px',
                        outline: 'none',
                      }}
                    >
                      {['Module 1', 'Module 2', 'Module 3', 'Module 4', 'Module 5'].map((m) => (
                        <option key={m} value={m}>
                          {m}
                        </option>
                      ))}
                    </select>
                  </div>
                )}

                {/* 3. Weak Topic Mode Sub-controls */}
                {examMode === 'WEAK_TOPIC_PRACTICE' && (
                  <div style={{ marginBottom: '20px' }}>
                    <label style={{ display: 'block', fontSize: '12px', fontWeight: 600, marginBottom: '6px' }}>
                      Identified Weak Topic
                    </label>
                    {loadingWeakTopics ? (
                      <p style={{ fontSize: '12px', color: 'var(--muted)' }}>Loading weak-topic evidence...</p>
                    ) : weakTopics.length > 0 ? (
                      <select
                        value={selectedWeakTopic}
                        onChange={(e) => setSelectedWeakTopic(e.target.value)}
                        style={{
                          width: '100%',
                          background: 'var(--panel3)',
                          border: '1px solid var(--line)',
                          color: 'var(--text)',
                          padding: '12px 14px',
                          borderRadius: '12px',
                          fontSize: '13px',
                          outline: 'none',
                        }}
                      >
                        {weakTopics.map((wt) => (
                          <option key={wt.topic} value={wt.topic}>
                            {wt.topic} (Avg: {wt.quiz_average_percentage !== null ? `${wt.quiz_average_percentage}%` : 'N/A'}, {wt.incorrect_answers} incorrect)
                          </option>
                        ))}
                      </select>
                    ) : (
                      <div
                        style={{
                          padding: '12px 14px',
                          borderRadius: '12px',
                          background: 'var(--panel2)',
                          border: '1px solid var(--line)',
                          color: 'var(--muted)',
                          fontSize: '12px',
                        }}
                      >
                        We don't have enough assessment evidence to identify weak topics yet. Complete a Subject Practice or Knowledge Check first!
                      </div>
                    )}
                  </div>
                )}

                {/* Form Row 3: Questions */}
                <div style={{ marginBottom: 24 }}>
                  <span style={{ display: 'block', fontSize: 13, fontWeight: 600, marginBottom: 8 }}>
                    Questions
                  </span>
                  <Segmented
                    role="radiogroup"
                    ariaLabel="Questions"
                    value={String(questionCount)}
                    onChange={(val) => setQuestionCount(Number(val))}
                    options={[
                      { value: '5', label: '5' },
                      { value: '10', label: '10' },
                      { value: '15', label: '15' },
                      { value: '20', label: '20' },
                    ]}
                  />
                </div>

                {/* Start Button */}
                {(() => {
                  const missingPyqs =
                    examMode === 'PYQ_PRACTICE' &&
                    (!availability?.has_pyqs || availability.available_years.length === 0);
                  const missingWeak = examMode === 'WEAK_TOPIC_PRACTICE' && weakTopics.length === 0;
                  const isDisabled = generatingExam || !selectedSubjectId || missingPyqs || missingWeak;
                  const reason = !selectedSubjectId
                    ? 'Choose a subject to start.'
                    : missingPyqs
                      ? 'No previous-year papers available for this subject.'
                      : missingWeak
                        ? 'No weak topics flagged for this subject yet.'
                        : null;
                  return (
                    <div>
                      <button
                        type="button"
                        className="primary-btn"
                        disabled={isDisabled}
                        onClick={handleGenerateExam}
                        style={{ width: '100%', padding: '14px', fontSize: 14, fontWeight: 600 }}
                      >
                        {generatingExam ? 'Generating questions...' : 'Start practice'}
                      </button>
                      {reason && <p className="ui-btn-reason">{reason}</p>}
                    </div>
                  );
                })()}
              </div>
              )
            )}
          </section>

          {!examPractice && (
            <p style={{ margin: '14px 0 0', fontSize: 13, color: 'var(--muted)' }}>
              Marked against KTU marking keys.
            </p>
          )}
        </div>
      )}

      {/* ========================================================================= */}
      {/* TAB 2: KNOWLEDGE CHECK                                                    */}
      {/* ========================================================================= */}
      {activeTab === 'KNOWLEDGE_CHECK' && (
        <div className="practice-start-wrap">
          <section className="quiz-card">
            {loadingQuiz ? (
              <div className="quiz-empty-box">
                <h2>Checking knowledge check...</h2>
                <p>Fetching your grounded KTU academic evaluation.</p>
              </div>
            ) : quizResult ? (
              <PracticeResultsView
                score={quizResult.score}
                totalQuestions={quizResult.total_questions}
                percentage={quizResult.percentage}
                earnedPoints={quizResult.earned_points ?? quizResult.score * 4}
                streakBonus={quizResult.streak_bonus}
                weakTopics={quizResult.weak_topics}
                results={quizResult.results}
                subjectId={selectedSubjectId}
                expandedResultIds={expandedResultIds}
                onToggleExpand={(qid) =>
                  setExpandedResultIds((prev) => ({ ...prev, [qid]: !prev[qid] }))
                }
                onStartAnother={() => {
                  setQuizResult(null);
                  handleGenerateQuiz();
                }}
                onOpenHistory={() => setActiveTab('HISTORY')}
              />
            ) : quiz && quiz.status === 'COMPLETED' ? (
              <div className="quiz-result">
                <div className="result-icon">
                  <Icon name="checkMark" size={24} />
                </div>
                <span className="eyebrow">Today's knowledge check</span>
                <h2>Already completed today</h2>
                <p>
                  You have already finished today's knowledge check. Your score and weak topics have been recorded.
                </p>
                <div style={{ display: 'flex', gap: '12px', justifyContent: 'center', marginTop: '20px', flexWrap: 'wrap' }}>
                  <Link to="/progress" className="primary-btn">
                    View progress
                  </Link>
                  <Link to="/assistant" className="outline-btn">
                    Return to assistant
                  </Link>
                </div>
              </div>
            ) : quiz && currentQuizQuestion ? (
              <>
                <div className="practice-q-header">
                  <span>
                    Question {quizIndex + 1} of {quiz.questions.length}
                  </span>
                  <div className="practice-q-header-meta">
                    {currentQuizQuestion.possible_points != null && (
                      <span>{currentQuizQuestion.possible_points} pts</span>
                    )}
                    <span className="practice-q-time">
                      <Icon name="clock" size={14} /> ~{quiz.estimated_minutes || 5} min total
                    </span>
                  </div>
                </div>

                <div className="practice-progress-track">
                  <div
                    className="practice-progress-fill"
                    style={{ width: `${((quizIndex + 1) / quiz.questions.length) * 100}%` }}
                  />
                </div>

                <div className="practice-q-meta-row">
                  <span className="practice-q-meta-text">
                    {[quiz.subject_code, currentQuizQuestion.module || quiz.module, 'Knowledge check']
                      .filter(Boolean)
                      .join(' · ')}
                  </span>

                  <div className="quiz-badge-wrap">
                    <Chip>AI Generated</Chip>
                  </div>
                </div>

                <h2 className="practice-question-text">{currentQuizQuestion.question_text}</h2>

                {((currentQuizQuestion.options && currentQuizQuestion.options.length > 0) ||
                  currentQuizQuestion.question_type === 'TRUE_FALSE') ? (
                  <div
                    className="practice-mcq-list"
                    role="radiogroup"
                    aria-label={`Question ${quizIndex + 1} options`}
                  >
                    {(currentQuizQuestion.question_type === 'TRUE_FALSE'
                      ? ['True', 'False']
                      : currentQuizQuestion.options || []
                    ).map((opt, i) => {
                      const letter = String.fromCharCode(65 + i);
                      const isSelected =
                        currentQuizQuestion.question_type === 'TRUE_FALSE'
                          ? quizAnswers[currentQuizQuestion.id]?.toLowerCase() === opt.toLowerCase()
                          : quizAnswers[currentQuizQuestion.id] === opt;
                      return (
                        <label
                          key={opt}
                          className={`practice-mcq-option${isSelected ? ' is-selected' : ''}`}
                        >
                          <input
                            type="radio"
                            name={`quiz-q-${currentQuizQuestion.id}`}
                            value={opt}
                            aria-label={`${letter}: ${opt}`}
                            checked={isSelected}
                            onChange={() => {
                              setQuizAnswers((prev) => ({ ...prev, [currentQuizQuestion.id]: opt }));
                              handleStageQuizAnswer(currentQuizQuestion.id, opt);
                            }}
                          />
                          <span className="practice-mcq-key" aria-hidden="true">
                            {letter}
                          </span>
                          <span className="practice-mcq-label">{opt}</span>
                        </label>
                      );
                    })}
                  </div>
                ) : (
                  <div className="practice-short-answer">
                    <label htmlFor={`quiz-answer-${currentQuizQuestion.id}`} className="practice-answer-label">
                      Your answer
                    </label>
                    <textarea
                      id={`quiz-answer-${currentQuizQuestion.id}`}
                      className="practice-textarea"
                      placeholder="Type your academic response here (evaluated against KTU syllabus context)..."
                      value={quizAnswers[currentQuizQuestion.id] || ''}
                      onChange={(e) =>
                        setQuizAnswers((prev) => ({ ...prev, [currentQuizQuestion.id]: e.target.value }))
                      }
                      onBlur={(e) => handleStageQuizAnswer(currentQuizQuestion.id, e.target.value)}
                      rows={4}
                    />
                  </div>
                )}

                {currentQuizQuestion && (
                  <QuestionTutorControls
                    key={currentQuizQuestion.id}
                    questionId={currentQuizQuestion.id}
                    source="quiz"
                    subjectId={selectedSubjectId || undefined}
                    concept={currentQuizQuestion.topic || quiz.topic}
                    showHintButton={adaptiveFeatures.hint}
                    showConfidenceInput={adaptiveFeatures.mastery || adaptiveFeatures.plan}
                    confidence={quizConfidence[currentQuizQuestion.id]}
                    onConfidenceChange={(val) =>
                      setQuizConfidence((prev) => ({ ...prev, [currentQuizQuestion.id]: val }))
                    }
                    maxHintLevelUsed={quizHintsUsed[currentQuizQuestion.id] || 0}
                    onMaxHintLevelChange={(lvl) =>
                      setQuizHintsUsed((prev) => ({ ...prev, [currentQuizQuestion.id]: lvl }))
                    }
                    disabled={submittingQuiz}
                  />
                )}

                {quizError && (
                  <div className="error-banner" role="alert" style={{ marginTop: 16 }}>
                    <Icon name="alert" size={18} />
                    <span>{quizError}</span>
                  </div>
                )}

                {confirmQuizUnanswered && (
                  <p className="practice-confirm-note" role="status">
                    You've answered {quizAnsweredCount} of {quiz.questions.length}. Submit anyway?
                  </p>
                )}

                <div className="practice-q-footer">
                  <button
                    type="button"
                    className="outline-btn practice-prev-btn"
                    disabled={quizIndex === 0}
                    onClick={() => setQuizIndex((i) => Math.max(0, i - 1))}
                  >
                    <Icon name="chevronLeft" size={15} />
                    <span>Previous</span>
                  </button>

                  {!confirmQuizUnanswered && (
                    <span className="practice-q-answered">
                      {quizAnsweredCount} of {quiz.questions.length} answered
                    </span>
                  )}

                  {quizIndex < quiz.questions.length - 1 ? (
                    <button
                      type="button"
                      className="primary-btn practice-next-btn"
                      onClick={() => setQuizIndex((i) => Math.min(quiz.questions.length - 1, i + 1))}
                    >
                      Next <Icon name="chevronRight" size={15} />
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="primary-btn practice-next-btn"
                      disabled={submittingQuiz}
                      onClick={() => {
                        if (quizAnsweredCount < quiz.questions.length && !confirmQuizUnanswered) {
                          setConfirmQuizUnanswered(true);
                          return;
                        }
                        handleSubmitQuiz();
                      }}
                    >
                      {submittingQuiz
                        ? 'Submitting…'
                        : confirmQuizUnanswered
                          ? 'Confirm submit'
                          : 'Submit answers'}
                    </button>
                  )}
                </div>
              </>
            ) : (
              <div className="quiz-empty-box">
                <h2>Check what you've learned</h2>
                <p>
                  KTU AI generates personalized knowledge checks grounded in your recent KTU questions, chats, and
                  daily tasks.
                </p>

                {quizError && (
                  <div className="error-banner" role="alert" style={{ marginBottom: 18, textAlign: 'left' }}>
                    <Icon name="alert" size={18} />
                    <span>{quizError}</span>
                  </div>
                )}

                <button
                  type="button"
                  className="primary-btn"
                  disabled={generatingQuiz}
                  onClick={handleGenerateQuiz}
                >
                  {generatingQuiz ? 'Generating from KTU context…' : "Generate today's knowledge check"}
                </button>
              </div>
            )}
          </section>
        </div>
      )}

      {/* ========================================================================= */}
      {/* TAB 3: PRACTICE HISTORY                                                   */}
      {/* ========================================================================= */}
      {activeTab === 'HISTORY' && (
        <div>
          {historyError ? (
            <ErrorState thing="practice history" onRetry={loadExamHistory} />
          ) : (
            <div className="paper-list">
              <div className="history-card-header">
                <h3 className="history-card-title">Exam practice history</h3>
                <button
                  type="button"
                  className="outline-btn"
                  onClick={loadExamHistory}
                  style={{ fontSize: '13px', padding: '6px 14px', minHeight: 36 }}
                >
                  Refresh
                </button>
              </div>

              {loadingHistory ? (
                <div style={{ padding: '16px 20px', display: 'grid', gap: 14 }} aria-busy="true">
                  {[1, 2, 3].map((n) => (
                    <Skeleton key={n} width="100%" height={48} />
                  ))}
                </div>
              ) : historyItems.length > 0 ? (
              historyItems.map((item) => {
                const formattedDate = new Date(item.created_at).toLocaleDateString(undefined, {
                  month: 'short',
                  day: 'numeric',
                  year: 'numeric',
                });
                const titleText = `${item.subject_code ? `${item.subject_code} — ` : ''}${item.title}`;
                return (
                  <div key={item.id} className="history-row">
                    <div className="history-icon">
                      <Icon name={item.source_type === 'PYQ' ? 'file' : 'target'} size={18} />
                    </div>
                    <div className="history-text">
                      <div className="history-title" title={titleText}>
                        {titleText}
                      </div>
                      <div className="history-meta">
                        {formatHistoryMode(item.mode, item.source_type)} · {item.question_count} questions ·{' '}
                        <span style={{ whiteSpace: 'nowrap' }}>{formattedDate}</span>
                      </div>
                    </div>
                    <div className="history-score">
                      {item.percentage !== null && item.percentage !== undefined ? (
                        <span className="history-pct">{item.percentage}%</span>
                      ) : (
                        <span className="history-pending">Pending</span>
                      )}
                      <Chip>
                        {item.source_type === 'PYQ'
                          ? `PYQ ${item.exam_year || ''}`.trim()
                          : 'AI Practice'}
                      </Chip>
                    </div>
                  </div>
                );
              })
            ) : (
              <div style={{ padding: '48px 20px', textAlign: 'center', color: 'var(--muted)' }}>
                <h4 style={{ margin: '0 0 6px', fontSize: '16px', color: 'var(--ink)' }}>
                  No exam practice history yet
                </h4>
                <p style={{ margin: 0, fontSize: '13px' }}>
                  Complete your first practice session to track your scores here.
                </p>
                <button
                  type="button"
                  className="primary-btn"
                  onClick={() => setActiveTab('EXAM_PRACTICE')}
                  style={{ marginTop: '18px' }}
                >
                  Start an exam practice
                </button>
              </div>
            )}
            </div>
          )}
        </div>
      )}

      {/* Badge Unlock Celebration Modal (Phase 5) */}
      {unlockedBadgeModal && (
        <div style={{
          position: 'fixed',
          top: 0,
          left: 0,
          right: 0,
          bottom: 0,
          background: 'var(--scrim)',
          backdropFilter: 'blur(8px)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          zIndex: 9999,
          padding: '20px',
        }}>
          <div style={{
            background: 'var(--surface)',
            border: '1px solid var(--line)',
            boxShadow: 'none',
            borderRadius: '20px',
            maxWidth: '400px',
            width: '100%',
            padding: '36px 24px',
            textAlign: 'center',
          }}>
            <div style={{
              fontSize: '11px',
              fontWeight: 800,
              letterSpacing: '0.14em',
              color: 'var(--warning)',
              textTransform: 'uppercase',
              marginBottom: '16px',
            }}>
              BADGE UNLOCKED
            </div>

            <div style={{
              width: '84px',
              height: '84px',
              margin: '0 auto 18px',
              borderRadius: '50%',
              background: 'var(--warning-subtle)',
              border: '2px solid var(--warning)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              boxShadow: 'none',
              color: 'var(--warning)',
            }}>
              <Icon name="award" size={42} />
            </div>

            <h3 style={{ fontSize: '20px', fontWeight: 800, margin: '0 0 8px', color: 'var(--on-accent)' }}>
              {unlockedBadgeModal.name}
            </h3>
            <p style={{ fontSize: '13px', color: 'var(--muted)', lineHeight: 1.5, margin: '0 0 16px' }}>
              "{unlockedBadgeModal.description}"
            </p>

            {unlockedBadgeModal.bonus_points > 0 && (
              <div style={{
                display: 'inline-block',
                padding: '6px 16px',
                background: 'var(--warning-subtle)',
                border: '1px solid var(--warning)',
                borderRadius: '20px',
                color: 'var(--warning)',
                fontWeight: 700,
                fontSize: '13px',
                marginBottom: '22px',
              }}>
                +{unlockedBadgeModal.bonus_points} bonus pts
              </div>
            )}

            <div>
              <button
                type="button"
                className="primary-btn"
                style={{ width: '100%', padding: '12px', fontSize: '14px', fontWeight: 700 }}
                onClick={() => setUnlockedBadgeModal(null)}
              >
                Continue
              </button>
            </div>
          </div>
        </div>
      )}
    </Page>
  );
}
