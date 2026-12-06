import { useState, useEffect, useRef } from 'react';
import { Link } from 'react-router-dom';
import { Icon } from './Icons';
import { api } from '../services/api';
import { useAdaptiveFeatures } from '../hooks/useAdaptiveFeatures';
import QuestionTutorControls from './adaptive/QuestionTutorControls';
import type {
  DailyTask,
  DailyTaskVerificationQuestion,
  DailyTaskVerificationResult,
} from '../types';

interface TaskCardProps {
  initialTask?: DailyTask | null;
  onTaskUpdated?: () => void;
}

export default function TaskCard({ initialTask, onTaskUpdated }: TaskCardProps) {
  const [task, setTask] = useState<DailyTask | null>(initialTask ?? null);
  const [loading, setLoading] = useState(initialTask === undefined);
  const [acting, setActing] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);

  // Study / Details modal
  const [isStudyModalOpen, setIsStudyModalOpen] = useState(false);

  // Verification Test state
  const [isTestModalOpen, setIsTestModalOpen] = useState(false);
  const [testStage, setTestStage] = useState<'IDLE' | 'LOADING' | 'TAKING' | 'SUBMITTING' | 'RESULT' | 'ERROR'>('IDLE');
  const [testQuestions, setTestQuestions] = useState<DailyTaskVerificationQuestion[]>([]);
  const [userAnswers, setUserAnswers] = useState<Record<string, string>>({});
  const [testResult, setTestResult] = useState<DailyTaskVerificationResult | null>(null);
  const [testError, setTestError] = useState<string | null>(null);
  const [testConfidence, setTestConfidence] = useState<Record<string, number>>({});
  const [testHintsUsed, setTestHintsUsed] = useState<Record<string, number>>({});
  const testLastInteractionRef = useRef<number>(Date.now());
  const testResponseMsRef = useRef<Record<string, number>>({});

  const stagedTestKeys = useRef<Set<string>>(new Set());

  const adaptiveFeatures = useAdaptiveFeatures({
    probeRead: isTestModalOpen,
    probeHint: isTestModalOpen,
  });

  const recordQuestionTiming = (questionId: string) => {
    const now = Date.now();
    const delta = Math.max(0, now - testLastInteractionRef.current);
    testResponseMsRef.current[questionId] = (testResponseMsRef.current[questionId] || 0) + delta;
    testLastInteractionRef.current = now;
  };

  const handleStageTestAnswer = (questionId: string, answer: string) => {
    if (!task || !answer) return;
    const key = `${task.id}:${questionId}:${answer}`;
    if (stagedTestKeys.current.has(key)) return;
    stagedTestKeys.current.add(key);
    api.dailyTasks.stageVerificationAnswer(task.id, questionId, answer).catch(() => {
      // Ignore background staging failures; fallback to submit evaluation
    });
  };

  useEffect(() => {
    if (initialTask !== undefined) {
      setTask(initialTask);
      setLoading(false);
    } else {
      loadTodayTask();
    }
  }, [initialTask]);

  async function loadTodayTask() {
    setLoading(true);
    try {
      const todayTask = await api.dailyTasks.getToday();
      setTask(todayTask);
    } catch {
      setTask(null);
    } finally {
      setLoading(false);
    }
  }

  async function handleGenerate() {
    setActing(true);
    setFeedback(null);
    try {
      const res = await api.dailyTasks.generate();
      setTask(res.task);
      setFeedback(res.message);
      if (onTaskUpdated) onTaskUpdated();
    } catch (err: any) {
      setFeedback(err?.message || 'Unable to generate daily task right now.');
    } finally {
      setActing(false);
    }
  }

  async function handleStartVerification() {
    if (!task) return;
    setIsStudyModalOpen(false);
    setIsTestModalOpen(true);
    setTestStage('LOADING');
    setTestError(null);
    setUserAnswers({});
    setTestResult(null);
    setTestConfidence({});
    setTestHintsUsed({});
    testResponseMsRef.current = {};

    try {
      const quizRes = await api.dailyTasks.generateVerification(task.id);
      setTestQuestions(quizRes.questions || []);
      testLastInteractionRef.current = Date.now();
      setTestStage('TAKING');
    } catch (err: any) {
      setTestError(err?.message || 'Failed to generate verification quiz. Please try again.');
      setTestStage('ERROR');
    }
  }

  async function handleSubmitVerification() {
    if (!task) return;
    setTestStage('SUBMITTING');
    setTestError(null);

    const includeTelemetry =
      adaptiveFeatures.plan || adaptiveFeatures.mastery || adaptiveFeatures.concepts || adaptiveFeatures.hint;
    const answersPayload = testQuestions.map((q) => {
      const base: {
        question_id: string;
        answer: string;
        confidence?: number;
        hints_used?: number;
        response_ms?: number;
      } = {
        question_id: q.id,
        answer: userAnswers[q.id] || '',
      };
      if (includeTelemetry) {
        if (testConfidence[q.id] !== undefined) base.confidence = testConfidence[q.id];
        if ((testHintsUsed[q.id] || 0) > 0) base.hints_used = testHintsUsed[q.id];
        if (testResponseMsRef.current[q.id] !== undefined) {
          base.response_ms = testResponseMsRef.current[q.id];
        }
      }
      return base;
    });

    try {
      const result = await api.dailyTasks.submitVerification(task.id, answersPayload);
      setTestResult(result);
      setTask(result.task);
      setTestStage('RESULT');
      if (onTaskUpdated) onTaskUpdated();
    } catch (err: any) {
      setTestError(err?.message || 'Failed to submit verification test.');
      setTestStage('ERROR');
    }
  }

  async function handleSkip() {
    if (!task) return;
    setActing(true);
    try {
      const res = await api.dailyTasks.skip(task.id);
      setTask(res.task);
      setFeedback('Task skipped.');
      setIsStudyModalOpen(false);
      if (onTaskUpdated) onTaskUpdated();
    } catch (err: any) {
      setFeedback(err?.message || 'Failed to skip task.');
    } finally {
      setActing(false);
    }
  }

  const isCompleted = task?.status === 'COMPLETED';
  const isSkipped = task?.status === 'SKIPPED';
  const needsReview = task?.verification_status === 'NEEDS_REVIEW';
  const scorePercent = task?.verification_score ?? null;

  return (
    <>
      <div className="daily-task-card">
        <div className="daily-task-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <div className="task-icon-badge">
              <Icon name="zap" size={17} />
            </div>
            <div>
              <span className="eyebrow" style={{ color: 'var(--accent)', margin: 0 }}>
                DAILY PERSONALIZED TASK
              </span>
              <h3 style={{ margin: '2px 0 0', fontSize: 15, fontWeight: 700 }}>
                Today's KTU Focus
              </h3>
            </div>
          </div>
          {task && (
            <span
              className={`status-pill ${
                isCompleted
                  ? 'active'
                  : isSkipped
                  ? 'not-started'
                  : needsReview
                  ? 'warning'
                  : 'review'
              }`}
            >
              {isCompleted
                ? `✓ Completed ${scorePercent !== null ? `(${scorePercent}%)` : ''}`
                : isSkipped
                ? 'Skipped'
                : needsReview
                ? `⚠ Needs Review (${scorePercent ?? 0}%)`
                : 'Verification Required'}
            </span>
          )}
        </div>

        {loading ? (
          <div style={{ padding: '24px 0', textAlign: 'center', color: 'var(--muted)', fontSize: 13 }}>
            <Icon name="sparkles" size={20} className="spin-icon" />
            <p style={{ margin: '8px 0 0' }}>Checking today's study task...</p>
          </div>
        ) : task ? (
          <div className="daily-task-body">
            <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', marginBottom: 8 }}>
              {task.subject_code && (
                <span className="task-meta-tag subject">{task.subject_code}</span>
              )}
              {task.module && <span className="task-meta-tag">{task.module}</span>}
              {task.topic && <span className="task-meta-tag type">{task.topic}</span>}
              <span className="task-meta-time">⏱ ~{task.estimated_minutes || 10} min</span>
            </div>

            <h4 style={{ margin: '4px 0 6px', fontSize: 15, color: 'var(--text)' }}>
              {task.title}
            </h4>
            <p style={{ margin: '0 0 14px', fontSize: 12, color: 'var(--muted)', lineHeight: 1.5 }}>
              {task.description}
            </p>

            {/* Informational banners */}
            {needsReview && (
              <div
                style={{
                  background: 'rgba(234, 153, 34, 0.1)',
                  border: '1px solid rgba(234, 153, 34, 0.3)',
                  borderRadius: 10,
                  padding: '10px 14px',
                  marginBottom: 14,
                  fontSize: 12,
                  color: 'var(--text)',
                  display: 'flex',
                  alignItems: 'center',
                  gap: 8,
                }}
              >
                <Icon name="help" size={16} style={{ color: 'var(--warning)', flexShrink: 0 }} />
                <span>
                  Previous test scored <strong>{scorePercent}%</strong> (Required:{' '}
                  <strong>{task.passing_threshold ?? 70}%</strong>). Review the concepts and retry the
                  verification test to complete.
                </span>
              </div>
            )}

            {isCompleted && (
              <div
                style={{
                  background: 'rgba(34, 197, 94, 0.1)',
                  border: '1px solid rgba(34, 197, 94, 0.3)',
                  borderRadius: 10,
                  padding: '10px 14px',
                  marginBottom: 14,
                  fontSize: 12,
                  color: 'var(--text)',
                  display: 'flex',
                  alignItems: 'center',
                  gap: 8,
                }}
              >
                <Icon name="check" size={16} style={{ color: 'var(--green)', flexShrink: 0 }} />
                <span>
                  Verified complete with <strong>{scorePercent ?? 100}%</strong> score. 15 points
                  awarded toward topic mastery!
                </span>
              </div>
            )}

            {feedback && (
              <div className="task-feedback-message">
                <span>{feedback}</span>
              </div>
            )}

            <div className="daily-task-actions">
              {!isCompleted && !isSkipped ? (
                <>
                  <button
                    className="primary-btn"
                    onClick={handleStartVerification}
                    disabled={acting}
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: 6,
                      padding: '9px 15px',
                      fontSize: 12,
                      fontWeight: 600,
                    }}
                  >
                    <Icon name="target" size={15} />
                    <span>{needsReview ? 'Retry Verification Test' : 'Take Verification Test'}</span>
                  </button>

                  <button
                    className="outline-btn"
                    onClick={() => setIsStudyModalOpen(true)}
                    style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '9px 13px', fontSize: 12 }}
                  >
                    <Icon name="file" size={15} />
                    <span>Study Task</span>
                  </button>

                  {task.topic && (
                    <Link
                      to={`/assistant?topic=${encodeURIComponent(task.topic)}`}
                      className="outline-btn"
                      style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '8px 12px', fontSize: 12 }}
                    >
                      <Icon name="assistant" size={15} />
                      <span>Study in AI</span>
                    </Link>
                  )}

                  <button
                    className="subtle-btn"
                    onClick={handleSkip}
                    disabled={acting}
                    style={{ marginLeft: 'auto', fontSize: 11, color: 'var(--muted2)' }}
                  >
                    Skip
                  </button>
                </>
              ) : (
                <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 8,
                      fontSize: 12,
                      color: isCompleted ? 'var(--green)' : 'var(--muted)',
                    }}
                  >
                    <Icon name={isCompleted ? 'check' : 'zap'} size={16} />
                    <span>{isCompleted ? 'Verified and completed for today' : 'Task was skipped'}</span>
                  </div>
                  <button
                    className="subtle-btn"
                    onClick={() => setIsStudyModalOpen(true)}
                    style={{ fontSize: 12, padding: '4px 8px' }}
                  >
                    View Details
                  </button>
                </div>
              )}
            </div>
          </div>
        ) : (
          <div className="daily-task-empty">
            <p style={{ margin: '0 0 14px', fontSize: 12, color: 'var(--muted)', lineHeight: 1.4 }}>
              Generate today's personalized task tailored to your KTU syllabus study history and knowledge check
              performance.
            </p>
            {feedback && <div className="task-feedback-message" style={{ marginBottom: 12 }}>{feedback}</div>}
            <button
              className="primary-btn"
              onClick={handleGenerate}
              disabled={acting}
              style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '10px 16px', fontSize: 12 }}
            >
              <Icon name="zap" size={15} />
              <span>{acting ? 'Generating Task...' : 'Generate Today’s Task'}</span>
            </button>
          </div>
        )}
      </div>

      {/* Accessible Study / Task Details Modal */}
      {isStudyModalOpen && task && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            zIndex: 1000,
            display: 'grid',
            placeItems: 'center',
            background: 'rgba(0, 0, 0, 0.7)',
            backdropFilter: 'blur(16px)',
            padding: 20,
          }}
          onClick={() => setIsStudyModalOpen(false)}
        >
          <div
            style={{
              width: '100%',
              maxWidth: 580,
              background: 'var(--panel2)',
              border: '1px solid var(--line)',
              borderRadius: 22,
              padding: '24px 28px',
              boxShadow: '0 25px 60px rgba(0,0,0,0.5)',
              position: 'relative',
              maxHeight: '90vh',
              overflowY: 'auto',
            }}
            onClick={(e) => e.stopPropagation()}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 16 }}>
              <div>
                <span className="eyebrow" style={{ color: 'var(--accent)', margin: 0 }}>
                  DAILY STUDY TASK • {task.task_type}
                </span>
                <h2 style={{ margin: '4px 0 0', fontSize: 18, fontWeight: 700, color: 'var(--text)' }}>
                  {task.title}
                </h2>
              </div>
              <button
                onClick={() => setIsStudyModalOpen(false)}
                style={{
                  background: 'transparent',
                  border: 0,
                  color: 'var(--muted)',
                  cursor: 'pointer',
                  fontSize: 20,
                  padding: '4px 8px',
                  borderRadius: 6,
                }}
              >
                ✕
              </button>
            </div>

            <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', marginBottom: 18 }}>
              {task.subject_code && (
                <span className="task-meta-tag subject">{task.subject_code}</span>
              )}
              {task.subject_name && (
                <span className="task-meta-tag">{task.subject_name}</span>
              )}
              {task.module && <span className="task-meta-tag">{task.module}</span>}
              {task.topic && <span className="task-meta-tag type">{task.topic}</span>}
              <span className="task-meta-time">⏱ ~{task.estimated_minutes || 10} minutes</span>
            </div>

            <div
              style={{
                background: 'var(--panel3, var(--panel))',
                borderRadius: 14,
                padding: '18px 20px',
                border: '1px solid var(--line)',
                marginBottom: 20,
              }}
            >
              <h4 style={{ margin: '0 0 10px', fontSize: 13, fontWeight: 600, color: 'var(--text)' }}>
                Learning Objective & Instructions
              </h4>
              <p style={{ margin: 0, fontSize: 13, color: 'var(--text)', lineHeight: 1.6, whiteSpace: 'pre-wrap' }}>
                {task.description}
              </p>
            </div>

            <div
              style={{
                background: 'rgba(59, 130, 246, 0.08)',
                border: '1px solid rgba(59, 130, 246, 0.2)',
                borderRadius: 12,
                padding: '12px 16px',
                fontSize: 12,
                color: 'var(--text)',
                marginBottom: 20,
                display: 'flex',
                alignItems: 'center',
                gap: 8,
              }}
            >
              <Icon name="shield" size={16} style={{ color: 'var(--accent)' }} />
              <span>
                <strong>Verification Requirement:</strong> You must score at least{' '}
                <strong>{task.passing_threshold ?? 70}%</strong> on the 5-question verification test to earn
                points and complete this task.
              </span>
            </div>

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, alignItems: 'center' }}>
              <button
                className="outline-btn"
                onClick={() => setIsStudyModalOpen(false)}
                style={{ fontSize: 12, padding: '9px 14px' }}
              >
                Close
              </button>
              {task.topic && (
                <Link
                  to={`/assistant?topic=${encodeURIComponent(task.topic)}`}
                  className="outline-btn"
                  onClick={() => setIsStudyModalOpen(false)}
                  style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '9px 14px', fontSize: 12 }}
                >
                  <Icon name="assistant" size={15} />
                  <span>Study in Assistant</span>
                </Link>
              )}
              {!isCompleted && !isSkipped && (
                <button
                  className="primary-btn"
                  onClick={handleStartVerification}
                  style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '9px 16px', fontSize: 12 }}
                >
                  <Icon name="target" size={15} />
                  <span>Take Verification Test</span>
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Verification Quiz Runner Modal */}
      {isTestModalOpen && task && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            zIndex: 1100,
            display: 'grid',
            placeItems: 'center',
            background: 'rgba(0, 0, 0, 0.75)',
            backdropFilter: 'blur(16px)',
            padding: 20,
          }}
          onClick={() => {
            if (testStage === 'RESULT' || testStage === 'ERROR') {
              setIsTestModalOpen(false);
            }
          }}
        >
          <div
            style={{
              width: '100%',
              maxWidth: 640,
              background: 'var(--panel2)',
              border: '1px solid var(--line)',
              borderRadius: 22,
              padding: '24px 28px',
              boxShadow: '0 25px 60px rgba(0,0,0,0.5)',
              position: 'relative',
              maxHeight: '92vh',
              overflowY: 'auto',
            }}
            onClick={(e) => e.stopPropagation()}
          >
            {/* Header */}
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 16 }}>
              <div>
                <span className="eyebrow" style={{ color: 'var(--accent)', margin: 0 }}>
                  DAILY TASK VERIFICATION • {task.subject_code}
                </span>
                <h2 style={{ margin: '4px 0 0', fontSize: 18, fontWeight: 700, color: 'var(--text)' }}>
                  {task.title}
                </h2>
                <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 4 }}>
                  Passing Score Required: <strong>{task.passing_threshold ?? 70}%</strong>
                </div>
              </div>
              <button
                onClick={() => setIsTestModalOpen(false)}
                style={{
                  background: 'transparent',
                  border: 0,
                  color: 'var(--muted)',
                  cursor: 'pointer',
                  fontSize: 20,
                  padding: '4px 8px',
                  borderRadius: 6,
                }}
              >
                ✕
              </button>
            </div>

            {/* Stage: Loading */}
            {testStage === 'LOADING' && (
              <div style={{ padding: '40px 0', textAlign: 'center', color: 'var(--muted)' }}>
                <Icon name="sparkles" size={28} className="spin-icon" style={{ color: 'var(--accent)' }} />
                <h4 style={{ margin: '14px 0 6px', color: 'var(--text)', fontSize: 15 }}>
                  Generating Grounded Verification Test...
                </h4>
                <p style={{ margin: 0, fontSize: 12, color: 'var(--muted)' }}>
                  Extracting 5 assessment questions directly from your KTU syllabus notes.
                </p>
              </div>
            )}

            {/* Stage: Submitting */}
            {testStage === 'SUBMITTING' && (
              <div style={{ padding: '40px 0', textAlign: 'center', color: 'var(--muted)' }}>
                <Icon name="sparkles" size={28} className="spin-icon" style={{ color: 'var(--accent)' }} />
                <h4 style={{ margin: '14px 0 6px', color: 'var(--text)', fontSize: 15 }}>
                  Evaluating Your Answers...
                </h4>
                <p style={{ margin: 0, fontSize: 12, color: 'var(--muted)' }}>
                  Verifying conceptual accuracy and updating topic mastery.
                </p>
              </div>
            )}

            {/* Stage: Error */}
            {testStage === 'ERROR' && (
              <div style={{ padding: '24px 0', textAlign: 'center' }}>
                <div style={{ color: 'var(--warning)', marginBottom: 12 }}>
                  <Icon name="help" size={32} />
                </div>
                <h4 style={{ margin: '0 0 8px', color: 'var(--text)', fontSize: 15 }}>Unable to Complete Test</h4>
                <p style={{ margin: '0 0 20px', fontSize: 13, color: 'var(--muted)' }}>
                  {testError || 'An unexpected error occurred.'}
                </p>
                <div style={{ display: 'flex', gap: 10, justifyContent: 'center' }}>
                  <button className="outline-btn" onClick={() => setIsTestModalOpen(false)}>
                    Close
                  </button>
                  <button className="primary-btn" onClick={handleStartVerification}>
                    Try Again
                  </button>
                </div>
              </div>
            )}

            {/* Stage: Taking Test */}
            {testStage === 'TAKING' && (
              <div>
                <p style={{ fontSize: 12, color: 'var(--muted)', margin: '0 0 18px', lineHeight: 1.5 }}>
                  Answer the following 5 questions to verify your understanding. A score of at least 70% is
                  required to complete the task and earn points.
                </p>

                <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
                  {testQuestions.map((q, idx) => {
                    const isMCQ = q.question_type === 'MCQ' || (q.options && q.options.length > 0);
                    return (
                      <div
                        key={q.id}
                        style={{
                          background: 'var(--panel3, var(--panel))',
                          border: '1px solid var(--line)',
                          borderRadius: 14,
                          padding: '16px 18px',
                        }}
                      >
                        <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 8 }}>
                          <span
                            style={{
                              fontSize: 11,
                              fontWeight: 700,
                              color: 'var(--accent)',
                              textTransform: 'uppercase',
                              letterSpacing: '0.04em',
                            }}
                          >
                            Question {idx + 1} • {q.question_type.replace('_', ' ')}
                          </span>
                        </div>

                        <p style={{ margin: '0 0 14px', fontSize: 13, fontWeight: 500, color: 'var(--text)', lineHeight: 1.5 }}>
                          {q.question_text}
                        </p>

                        {isMCQ && q.options ? (
                          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                            {q.options.map((opt, optIdx) => {
                              const isSelected = userAnswers[q.id] === opt;
                              return (
                                <button
                                  key={optIdx}
                                  type="button"
                                  onClick={() => {
                                    recordQuestionTiming(q.id);
                                    setUserAnswers((prev) => ({ ...prev, [q.id]: opt }));
                                    handleStageTestAnswer(q.id, opt);
                                  }}
                                  style={{
                                    textAlign: 'left',
                                    padding: '10px 14px',
                                    borderRadius: 10,
                                    fontSize: 12,
                                    border: isSelected
                                      ? '1.5px solid var(--accent)'
                                      : '1px solid var(--line)',
                                    background: isSelected
                                      ? 'rgba(59, 130, 246, 0.12)'
                                      : 'var(--panel2)',
                                    color: isSelected ? 'var(--text)' : 'var(--text-secondary, var(--text))',
                                    cursor: 'pointer',
                                    display: 'flex',
                                    alignItems: 'center',
                                    gap: 10,
                                    transition: 'all 0.15s ease',
                                  }}
                                >
                                  <span
                                    style={{
                                      width: 18,
                                      height: 18,
                                      borderRadius: '50%',
                                      border: isSelected
                                        ? '5px solid var(--accent)'
                                        : '1.5px solid var(--muted)',
                                      flexShrink: 0,
                                      display: 'inline-block',
                                    }}
                                  />
                                  <span>{opt}</span>
                                </button>
                              );
                            })}
                          </div>
                        ) : (
                          <textarea
                            rows={3}
                            placeholder="Type your concise answer based on what you studied..."
                            value={userAnswers[q.id] || ''}
                            onFocus={() => {
                              testLastInteractionRef.current = Date.now();
                            }}
                            onChange={(e) =>
                              setUserAnswers((prev) => ({ ...prev, [q.id]: e.target.value }))
                            }
                            onBlur={(e) => {
                              recordQuestionTiming(q.id);
                              handleStageTestAnswer(q.id, e.target.value);
                            }}
                            style={{
                              width: '100%',
                              background: 'var(--panel2)',
                              border: '1px solid var(--line)',
                              borderRadius: 10,
                              padding: '10px 12px',
                              color: 'var(--text)',
                              fontSize: 12,
                              lineHeight: 1.5,
                              fontFamily: 'inherit',
                              resize: 'vertical',
                              outline: 'none',
                            }}
                          />
                        )}
                        <QuestionTutorControls
                          questionId={q.id}
                          source="daily_task"
                          subjectId={task?.subject_id}
                          concept={task?.topic}
                          showHintButton={adaptiveFeatures.hint}
                          showConfidenceInput={
                            adaptiveFeatures.plan || adaptiveFeatures.mastery || adaptiveFeatures.concepts
                          }
                          confidence={testConfidence[q.id]}
                          onConfidenceChange={(val) =>
                            setTestConfidence((prev) => {
                              const next = { ...prev };
                              if (val === undefined) delete next[q.id];
                              else next[q.id] = val;
                              return next;
                            })
                          }
                          maxHintLevelUsed={testHintsUsed[q.id] || 0}
                          onMaxHintLevelChange={(lvl) =>
                            setTestHintsUsed((prev) => ({ ...prev, [q.id]: lvl }))
                          }
                        />
                      </div>
                    );
                  })}
                </div>

                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    marginTop: 22,
                    paddingTop: 16,
                    borderTop: '1px solid var(--line)',
                  }}
                >
                  <span style={{ fontSize: 12, color: 'var(--muted)' }}>
                    {Object.keys(userAnswers).length} of {testQuestions.length} answered
                  </span>

                  <div style={{ display: 'flex', gap: 10 }}>
                    <button
                      className="outline-btn"
                      onClick={() => setIsTestModalOpen(false)}
                      style={{ fontSize: 12, padding: '9px 14px' }}
                    >
                      Cancel
                    </button>
                    <button
                      className="primary-btn"
                      onClick={handleSubmitVerification}
                      disabled={testQuestions.length === 0}
                      style={{
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: 6,
                        padding: '9px 18px',
                        fontSize: 12,
                        fontWeight: 600,
                      }}
                    >
                      <Icon name="check" size={15} />
                      <span>Submit Verification</span>
                    </button>
                  </div>
                </div>
              </div>
            )}

            {/* Stage: Result */}
            {testStage === 'RESULT' && testResult && (
              <div>
                {testResult.passed ? (
                  <div
                    style={{
                      background: 'rgba(34, 197, 94, 0.1)',
                      border: '1px solid rgba(34, 197, 94, 0.3)',
                      borderRadius: 16,
                      padding: '20px 22px',
                      marginBottom: 20,
                      textAlign: 'center',
                    }}
                  >
                    <div
                      style={{
                        width: 44,
                        height: 44,
                        borderRadius: '50%',
                        background: 'rgba(34, 197, 94, 0.2)',
                        color: 'var(--green)',
                        display: 'grid',
                        placeItems: 'center',
                        margin: '0 auto 12px',
                      }}
                    >
                      <Icon name="check" size={24} />
                    </div>
                    <h3 style={{ margin: '0 0 6px', fontSize: 18, fontWeight: 700, color: 'var(--text)' }}>
                      Verification Passed!
                    </h3>
                    <div style={{ fontSize: 14, fontWeight: 600, color: 'var(--green)', marginBottom: 8 }}>
                      Score: {testResult.percentage}% (Required: {testResult.passing_threshold}%)
                    </div>
                    <div style={{ fontSize: 12, color: 'var(--muted)', maxWidth: 440, margin: '0 auto 14px' }}>
                      {testResult.message || 'Daily task verified and completed. Points awarded toward your subject mastery!'}
                    </div>
                    {testResult.earned_points > 0 && (
                      <div
                        style={{
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: 6,
                          background: 'rgba(34, 197, 94, 0.15)',
                          color: 'var(--green)',
                          padding: '4px 12px',
                          borderRadius: 20,
                          fontSize: 12,
                          fontWeight: 700,
                        }}
                      >
                        <Icon name="flame" size={14} />
                        <span>✦ +{testResult.earned_points} Daily Task</span>
                      </div>
                    )}
                  </div>
                ) : (
                  <div
                    style={{
                      background: 'rgba(234, 153, 34, 0.1)',
                      border: '1px solid rgba(234, 153, 34, 0.3)',
                      borderRadius: 16,
                      padding: '20px 22px',
                      marginBottom: 20,
                      textAlign: 'center',
                    }}
                  >
                    <div
                      style={{
                        width: 44,
                        height: 44,
                        borderRadius: '50%',
                        background: 'rgba(234, 153, 34, 0.2)',
                        color: 'var(--warning)',
                        display: 'grid',
                        placeItems: 'center',
                        margin: '0 auto 12px',
                      }}
                    >
                      <Icon name="help" size={24} />
                    </div>
                    <h3 style={{ margin: '0 0 6px', fontSize: 18, fontWeight: 700, color: 'var(--text)' }}>
                      Task Not Completed Yet
                    </h3>
                    <div style={{ fontSize: 14, fontWeight: 600, color: 'var(--warning)', marginBottom: 8 }}>
                      Score: {testResult.percentage}% (Required: {testResult.passing_threshold}%)
                    </div>
                    <div style={{ fontSize: 12, color: 'var(--muted)', maxWidth: 440, margin: '0 auto' }}>
                      Review this topic and try the verification test again. Your task remains active until
                      verified.
                    </div>
                  </div>
                )}

                {/* Weak concepts */}
                {testResult.weak_concepts && testResult.weak_concepts.length > 0 && (
                  <div
                    style={{
                      background: 'var(--panel3, var(--panel))',
                      borderRadius: 12,
                      padding: '12px 16px',
                      marginBottom: 16,
                      border: '1px solid var(--line)',
                    }}
                  >
                    <div style={{ fontSize: 11, fontWeight: 700, color: 'var(--warning)', marginBottom: 6 }}>
                      CONCEPTS TO REVIEW:
                    </div>
                    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                      {testResult.weak_concepts.map((c, i) => (
                        <span
                          key={i}
                          style={{
                            fontSize: 11,
                            padding: '3px 8px',
                            background: 'rgba(234, 153, 34, 0.15)',
                            color: 'var(--text)',
                            borderRadius: 6,
                          }}
                        >
                          {c}
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                {/* Detailed review breakdown */}
                <h4 style={{ margin: '16px 0 12px', fontSize: 13, fontWeight: 600, color: 'var(--text)' }}>
                  Question Review & Explanations
                </h4>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 14, marginBottom: 20 }}>
                  {testResult.results.map((r, i) => (
                    <div
                      key={r.question_id || i}
                      style={{
                        background: 'var(--panel3, var(--panel))',
                        border: `1px solid ${r.is_correct ? 'rgba(34, 197, 94, 0.3)' : 'rgba(239, 68, 68, 0.3)'}`,
                        borderRadius: 12,
                        padding: '14px 16px',
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 6 }}>
                        <span style={{ fontSize: 11, fontWeight: 600, color: 'var(--muted)' }}>
                          Question {i + 1}
                        </span>
                        <span
                          style={{
                            fontSize: 11,
                            fontWeight: 700,
                            color: r.is_correct ? 'var(--green)' : 'var(--red, #ef4444)',
                          }}
                        >
                          {r.is_correct ? '✓ Correct' : '✕ Incorrect'}
                        </span>
                      </div>
                      <p style={{ margin: '0 0 10px', fontSize: 12, fontWeight: 500, color: 'var(--text)' }}>
                        {r.question_text}
                      </p>
                      <div style={{ fontSize: 11, color: 'var(--muted)', marginBottom: 4 }}>
                        Your Answer:{' '}
                        <strong style={{ color: r.is_correct ? 'var(--green)' : 'var(--red, #ef4444)' }}>
                          {r.student_answer || 'No answer'}
                        </strong>
                      </div>
                      {!r.is_correct && (
                        <div style={{ fontSize: 11, color: 'var(--muted)', marginBottom: 4 }}>
                          Correct Answer: <strong style={{ color: 'var(--green)' }}>{r.correct_answer}</strong>
                        </div>
                      )}
                      {r.explanation && (
                        <div
                          style={{
                            marginTop: 8,
                            padding: '8px 10px',
                            background: 'var(--panel2)',
                            borderRadius: 8,
                            fontSize: 11,
                            color: 'var(--text-secondary, var(--text))',
                            lineHeight: 1.4,
                          }}
                        >
                          💡 <strong>Explanation:</strong> {r.explanation}
                        </div>
                      )}
                    </div>
                  ))}
                </div>

                {/* Footer Buttons */}
                <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, paddingTop: 10 }}>
                  {!testResult.passed ? (
                    <>
                      {task.topic && (
                        <Link
                          to={`/assistant?topic=${encodeURIComponent(task.topic)}`}
                          className="outline-btn"
                          onClick={() => setIsTestModalOpen(false)}
                          style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '9px 14px', fontSize: 12 }}
                        >
                          <Icon name="assistant" size={15} />
                          <span>Review in Assistant</span>
                        </Link>
                      )}
                      <button
                        className="primary-btn"
                        onClick={handleStartVerification}
                        style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '9px 16px', fontSize: 12 }}
                      >
                        <Icon name="target" size={15} />
                        <span>Retry Test</span>
                      </button>
                    </>
                  ) : (
                    <button
                      className="primary-btn"
                      onClick={() => setIsTestModalOpen(false)}
                      style={{ padding: '9px 20px', fontSize: 12 }}
                    >
                      Done
                    </button>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </>
  );
}

