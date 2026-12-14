import { authStorage } from './auth';
import type {
  AcademicDocument,
  AcademicSubject,
  AdminStats,
  ContentHealthResponse,
  DocumentQualityResponse,
  DocumentProcessingJob,
  ProcessingStatusResponse,
  Profile,
  QdrantConsistencyResponse,
  Quiz,
  QuizHistoryItem,
  QuizSubmitResult,
  User,
  ProgressOverview,
  SubjectProgressItem,
  SubjectDetail,
  TopicProgressItem,
  WeakTopicItem,
  RecentActivityItem,
  QuizPerformance,
  TaskPerformance,
  AdaptiveNextResponse,
  AdaptiveRecommendationsResponse,
  AdaptiveStudyPlan,
  ExamPractice,
  ExamPracticeGenerateRequest,
  ExamPracticeResult,
  ExamPracticeHistoryItem,
  ExamPracticeAvailability,
  ExamPracticeWeakTopic,
  RAGOverview,
  RAGQueryListResponse,
  RAGFailuresResponse,
  RAGSubjectCoverageItem,
  RAGDocumentCoverageResponse,
  RAGLatencyResponse,
  RAGCoverageResponse,
  RAGBenchmarkItem,
  RAGBenchmarkRunResponse,
  DailyTask,
  DailyTaskListResponse,
  DailyTaskGenerateResponse,
  DailyTaskActionResponse,
  DailyTaskVerificationQuizResponse,
  DailyTaskVerificationResult,
  DailyTaskVerificationAnswer,
  BadgesListResponse,
  LeaderboardResponse,
  DashboardSummaryResponse,
  PointHistoryResponse,
  StageAnswerResponse,
  NotificationListResponse,
  AnswerTelemetryPayload,
  AdaptivePlanV2Response,
  AdaptiveConceptsResponse,
  MasterySummaryResponse,
  HintRequestPayload,
  HintResponse,
  AdaptiveFeaturesResponse,
} from '../types';

const API_BASE = (import.meta.env.VITE_API_BASE_URL || '/api/v1').replace(/\/$/, '');
export const IS_MOCK_API = import.meta.env.VITE_MOCK_API === '1';

export class ApiHttpError extends Error {
  status: number;
  detail?: unknown;
  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.name = 'ApiHttpError';
    this.status = status;
    this.detail = detail;
  }
}

// Client-side SWR (Stale-While-Revalidate) Cache for instantaneous navigation
interface CacheEntry<T> {
  data: T;
  timestamp: number;
}

class ClientCache {
  private cache = new Map<string, CacheEntry<any>>();

  get<T>(key: string, maxAgeMs = 180_000): T | null {
    const entry = this.cache.get(key);
    if (!entry) return null;
    if (Date.now() - entry.timestamp > maxAgeMs) {
      return null;
    }
    return entry.data as T;
  }

  peek<T>(key: string): T | null {
    const entry = this.cache.get(key);
    return entry ? (entry.data as T) : null;
  }

  set<T>(key: string, data: T) {
    this.cache.set(key, { data, timestamp: Date.now() });
  }

  delete(key: string) {
    this.cache.delete(key);
  }

  invalidateStartingWith(prefix: string) {
    for (const key of this.cache.keys()) {
      if (key.startsWith(prefix)) {
        this.cache.delete(key);
      }
    }
  }

  clear() {
    this.cache.clear();
  }
}

export const apiCache = new ClientCache();

// In-flight deduplication caches to eliminate duplicate concurrent requests
let inFlightTodayTask: Promise<DailyTask | null> | null = null;
let inFlightOverview: Promise<ProgressOverview> | null = null;
let inFlightSummary: Promise<DashboardSummaryResponse> | null = null;
let inFlightSubjectProgress: Promise<{ items: SubjectProgressItem[]; total: number }> | null = null;
let inFlightBadges: Promise<BadgesListResponse> | null = null;
let inFlightSessions: Promise<{ sessions: Array<{ id: string; user_id: string; title: string; created_at: string; updated_at: string }>; total: number }> | null = null;
const inFlightAcademicSubjects = new Map<string, Promise<{ items: AcademicSubject[]; total: number }>>();

export function invalidateAppCaches() {
  inFlightTodayTask = null;
  inFlightOverview = null;
  inFlightSummary = null;
  inFlightSubjectProgress = null;
  inFlightBadges = null;
  inFlightSessions = null;
  inFlightAcademicSubjects.clear();
  apiCache.delete('dashboard_summary');
  apiCache.delete('progress_overview');
  apiCache.delete('progress_subjects');
  apiCache.delete('gamification_badges');
  apiCache.delete('daily_today');
  apiCache.delete('chat_sessions');
  apiCache.delete('notifications_list');
  apiCache.invalidateStartingWith('academic_subject_');
  apiCache.invalidateStartingWith('academic_documents_');
  apiCache.invalidateStartingWith('leaderboard_');
  apiCache.invalidateStartingWith('point_history_');
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const token = authStorage.getToken();
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(options?.headers as Record<string, string> || {}),
  };
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...options,
      headers,
    });
  } catch {
    throw new Error("Can't reach the KTU AI server. Check your connection.");
  }

  if (!response.ok) {
    let errorMessage = `API request failed: ${response.status}`;
    let errorDetail: unknown = undefined;
    try {
      const errJson = await response.json();
      errorDetail = errJson?.detail;
      if (errJson?.error?.message) {
        errorMessage = errJson.error.message;
      } else if (errJson?.detail) {
        errorMessage = typeof errJson.detail === 'string' ? errJson.detail : JSON.stringify(errJson.detail);
      }
    } catch {
      if (response.status === 401) {
        errorMessage = 'Your session has expired. Please log in again.';
      } else if (response.status === 403) {
        errorMessage = 'Access denied: insufficient permissions.';
      } else if (response.status === 429) {
        errorMessage = 'Rate limit exceeded. Please wait a moment before trying again.';
      } else if (response.status >= 500) {
        errorMessage = 'KTU AI service is temporarily unavailable. Please try again shortly.';
      }
    }

    if (response.status === 401 && token) {
      authStorage.clearToken();
    }

    throw new ApiHttpError(response.status, errorMessage, errorDetail);
  }
  return response.json() as Promise<T>;
}

export const api = {
  health: () => request<{ status: string; environment: string; version: string; database: { status: string; latency_ms?: number } }>('/health'),
  auth: {
    register: (data: { username: string; email: string; password: string }) =>
      request<{ access_token: string; token_type: string; user: User }>('/auth/register', {
        method: 'POST',
        body: JSON.stringify(data),
      }),
    login: (data: { username_or_email: string; password: string }) =>
      request<{ access_token: string; token_type: string; user: User }>('/auth/login', {
        method: 'POST',
        body: JSON.stringify(data),
      }),
    me: async () => {
      if (IS_MOCK_API) {
        const m = await import('../mocks/adaptiveFixtures');
        return m.getMockUser();
      }
      return request<User>('/auth/me');
    },
  },
  profile: {
    get: () => request<Profile>('/profile'),
    update: (data: { username?: string; active_semester?: string }) =>
      request<Profile>('/profile', {
        method: 'PATCH',
        body: JSON.stringify(data),
      }),
  },
  academic: {
    getSubjects: async (params?: { branch?: string; semester?: string }) => {
      if (IS_MOCK_API) {
        const m = await import('../mocks/adaptiveFixtures');
        return m.getMockSubjects();
      }
      const q = new URLSearchParams();
      if (params?.branch) q.append('branch', params.branch);
      if (params?.semester) q.append('semester', params.semester);
      const query = q.toString() ? `?${q.toString()}` : '';
      const key = query || 'default';
      const cacheKey = `academic_subjects_${key}`;
      const cached = apiCache.get<{ items: AcademicSubject[]; total: number }>(cacheKey, 300_000);
      if (cached) return Promise.resolve(cached);
      if (inFlightAcademicSubjects.has(key)) {
        return inFlightAcademicSubjects.get(key)!;
      }
      const p = (async () => {
        try {
          const res = await request<{ items: AcademicSubject[]; total: number }>(`/subjects${query}`);
          apiCache.set(cacheKey, res);
          return res;
        } finally {
          inFlightAcademicSubjects.delete(key);
        }
      })();
      inFlightAcademicSubjects.set(key, p);
      return p;
    },
    getDocuments: (params?: { subject_id?: string; document_type?: string; semester?: string; branch?: string }) => {
      const q = new URLSearchParams();
      if (params?.subject_id) q.append('subject_id', params.subject_id);
      if (params?.document_type) q.append('document_type', params.document_type);
      if (params?.semester) q.append('semester', params.semester);
      if (params?.branch) q.append('branch', params.branch);
      const query = q.toString() ? `?${q.toString()}` : '';
      const cacheKey = `academic_documents_${query || 'default'}`;
      const cached = apiCache.get<{ items: AcademicDocument[]; total: number }>(cacheKey, 300_000);
      if (cached) return Promise.resolve(cached);
      return request<{ items: AcademicDocument[]; total: number }>(`/documents${query}`).then((res) => {
        apiCache.set(cacheKey, res);
        return res;
      });
    },
    getSubject: (id: string) => {
      const cacheKey = `academic_subject_${id}`;
      const cached = apiCache.get<AcademicSubject>(cacheKey, 300_000);
      if (cached) return Promise.resolve(cached);
      return request<AcademicSubject>(`/subjects/${id}`).then((res) => {
        apiCache.set(cacheKey, res);
        return res;
      });
    },
  },
  admin: {
    getStats: () => request<AdminStats>('/admin/stats'),
    getSubjects: async (params?: { branch?: string; semester?: string }) => {
      if (IS_MOCK_API) {
        const m = await import('../mocks/adaptiveFixtures');
        return m.getMockSubjects();
      }
      const q = new URLSearchParams();
      if (params?.branch) q.append('branch', params.branch);
      if (params?.semester) q.append('semester', params.semester);
      const query = q.toString() ? `?${q.toString()}` : '';
      return request<{ items: AcademicSubject[]; total: number }>(`/admin/subjects${query}`);
    },
    getSubject: (id: string) => request<AcademicSubject>(`/admin/subjects/${id}`),
    createSubject: (data: { branch: string; semester: string; code: string; name: string; description?: string }) =>
      request<AcademicSubject>('/admin/subjects', {
        method: 'POST',
        body: JSON.stringify(data),
      }),
    updateSubject: (id: string, data: Partial<{ branch: string; semester: string; code: string; name: string; description?: string }>) =>
      request<AcademicSubject>(`/admin/subjects/${id}`, {
        method: 'PATCH',
        body: JSON.stringify(data),
      }),
    deleteSubject: (id: string) =>
      request<{ message: string; deleted_subject_id: string }>(`/admin/subjects/${id}`, {
        method: 'DELETE',
      }),
    getDocuments: (params?: { subject_id?: string; document_type?: string; quality_status?: string }) => {
      const q = new URLSearchParams();
      if (params?.subject_id) q.append('subject_id', params.subject_id);
      if (params?.document_type) q.append('document_type', params.document_type);
      if (params?.quality_status) q.append('quality_status', params.quality_status);
      const query = q.toString() ? `?${q.toString()}` : '';
      return request<{ items: AcademicDocument[]; total: number }>(`/admin/documents${query}`);
    },
    getDocument: (id: string) => request<AcademicDocument>(`/admin/documents/${id}`),
    uploadDocument: async (formData: FormData) => {
      const token = authStorage.getToken();
      const headers: Record<string, string> = {};
      if (token) headers['Authorization'] = `Bearer ${token}`;
      const response = await fetch(`${API_BASE}/admin/documents/upload`, {
        method: 'POST',
        headers,
        body: formData,
      });
      if (!response.ok) {
        let msg = `Upload failed (${response.status})`;
        try {
          const err = await response.json();
          msg = err?.error?.message || err?.detail || msg;
        } catch {}
        throw new Error(msg);
      }
      return response.json() as Promise<AcademicDocument>;
    },
    deleteDocument: (id: string) =>
      request<{ message: string; deleted_document_id: string }>(`/admin/documents/${id}`, {
        method: 'DELETE',
      }),
    processDocument: (id: string) =>
      request<DocumentProcessingJob>(`/admin/documents/${id}/process`, {
        method: 'POST',
      }),
    reprocessDocument: (id: string) =>
      request<DocumentProcessingJob>(`/admin/documents/${id}/reprocess`, {
        method: 'POST',
      }),
    getProcessingStatus: (id: string) =>
      request<ProcessingStatusResponse>(`/admin/documents/${id}/processing-status`),
    getContentHealth: () => request<ContentHealthResponse>('/admin/content-health'),
    getDocumentQuality: (id: string, checkQdrant: boolean = false) =>
      request<DocumentQualityResponse>(`/admin/documents/${id}/quality?check_qdrant=${checkQdrant}`),
    checkDocumentConsistency: (id: string) =>
      request<QdrantConsistencyResponse>(`/admin/documents/${id}/consistency`),

    // Phase 7B: RAG Quality, Evaluation & Intelligence
    getRAGOverview: () => request<RAGOverview>('/admin/rag/overview'),
    getRAGQueries: (params?: { limit?: number; offset?: number; grounding_status?: string; sufficient_only?: boolean }) => {
      const q = new URLSearchParams();
      if (params?.limit) q.append('limit', String(params.limit));
      if (params?.offset) q.append('offset', String(params.offset));
      if (params?.grounding_status) q.append('grounding_status', params.grounding_status);
      if (params?.sufficient_only !== undefined) q.append('sufficient_only', String(params.sufficient_only));
      const query = q.toString() ? `?${q.toString()}` : '';
      return request<RAGQueryListResponse>(`/admin/rag/queries${query}`);
    },
    getRAGFailures: () => request<RAGFailuresResponse>('/admin/rag/failures'),
    getRAGSubjects: () => request<RAGSubjectCoverageItem[]>('/admin/rag/subjects'),
    getRAGDocuments: (params?: { limit?: number }) => {
      const q = new URLSearchParams();
      if (params?.limit) q.append('limit', String(params.limit));
      const query = q.toString() ? `?${q.toString()}` : '';
      return request<RAGDocumentCoverageResponse>(`/admin/rag/documents${query}`);
    },
    getRAGLatency: () => request<RAGLatencyResponse>('/admin/rag/latency'),
    getRAGCoverage: () => request<RAGCoverageResponse>('/admin/rag/coverage'),
    getRAGBenchmarks: (params?: { category?: string; difficulty?: string }) => {
      const q = new URLSearchParams();
      if (params?.category) q.append('category', params.category);
      if (params?.difficulty) q.append('difficulty', params.difficulty);
      const query = q.toString() ? `?${q.toString()}` : '';
      return request<RAGBenchmarkItem[]>(`/admin/rag/benchmarks${query}`);
    },
    createRAGBenchmark: (data: {
      question: string;
      expected_subject_code?: string;
      expected_topic?: string;
      expected_module?: string;
      expected_document_ids?: string[];
      expected_chunk_ids?: string[];
      expected_answer?: string;
      category?: string;
      difficulty?: string;
    }) =>
      request<RAGBenchmarkItem>('/admin/rag/benchmarks', {
        method: 'POST',
        body: JSON.stringify(data),
      }),
    runRAGBenchmarks: (data?: { benchmark_ids?: string[]; limit?: number }) =>
      request<RAGBenchmarkRunResponse>('/admin/rag/benchmarks/run', {
        method: 'POST',
        body: JSON.stringify(data || {}),
      }),
  },
  chat: Object.assign(
    (message: string, history: unknown[]) =>
      request<{ answer: string; sources?: { title: string; page?: number }[] }>('/chat', {
        method: 'POST',
        body: JSON.stringify({ message, stream: false }),
      }),
    {
      sendMessage: (data: { message: string; session_id?: string | null }) =>
        request<{ session_id: string; message: string; answer: string; sources: Array<{ title: string; module?: string; topic?: string; page?: number; score?: number }>; role: string }>('/chat', {
          method: 'POST',
          body: JSON.stringify(data),
        }),
      streamMessage: async (
        data: { message: string; session_id?: string | null },
        onToken: (token: string, sessionId: string) => void,
        onComplete: (doneData: { session_id: string; sources: Array<{ title: string; module?: string; topic?: string; page?: number; score?: number }> }) => void,
        onError: (error: Error) => void,
        signal?: AbortSignal
      ) => {
        const token = authStorage.getToken();
        const headers: Record<string, string> = {
          'Content-Type': 'application/json',
        };
        if (token) headers['Authorization'] = `Bearer ${token}`;

        try {
          const response = await fetch(`${API_BASE}/chat`, {
            method: 'POST',
            headers,
            body: JSON.stringify({ ...data, stream: true }),
            signal,
          });

          if (!response.ok) {
            let msg = `Chat failed (${response.status})`;
            try {
              const err = await response.json();
              msg = err?.error?.message || err?.detail || msg;
            } catch {}
            throw new Error(msg);
          }

          const reader = response.body?.getReader();
          if (!reader) {
            throw new Error('Streaming response body not readable');
          }

          const decoder = new TextDecoder('utf-8');
          let buffer = '';

          while (true) {
            const { done, value } = await reader.read();
            if (done) break;

            buffer += decoder.decode(value, { stream: true });
            const lines = buffer.split('\n');
            buffer = lines.pop() || '';

            for (const line of lines) {
              const clean = line.trim();
              if (!clean.startsWith('data: ')) continue;
              const dataStr = clean.slice(6).trim();

              try {
                const parsed = JSON.parse(dataStr);
                if (parsed.error) {
                  throw new Error(parsed.error);
                }
                if (parsed.token) {
                  onToken(parsed.token, parsed.session_id);
                }
                if (parsed.done) {
                  onComplete({
                    session_id: parsed.session_id,
                    sources: parsed.sources || [],
                  });
                }
              } catch (jsonErr) {
                if (jsonErr instanceof Error && jsonErr.message !== 'Unexpected end of JSON input') {
                  // Ignore JSON parse errors on partial stream chunks
                }
              }
            }
          }
        } catch (err) {
          onError(err instanceof Error ? err : new Error(String(err)));
        }
      },
      getSessions: () => {
        const cached = apiCache.get<{ sessions: Array<{ id: string; user_id: string; title: string; created_at: string; updated_at: string }>; total: number }>('chat_sessions', 60_000);
        if (cached) return Promise.resolve(cached);
        if (inFlightSessions) return inFlightSessions;
        inFlightSessions = (async () => {
          try {
            const res = await request<{ sessions: Array<{ id: string; user_id: string; title: string; created_at: string; updated_at: string }>; total: number }>('/chat/sessions?limit=50');
            apiCache.set('chat_sessions', res);
            return res;
          } finally {
            inFlightSessions = null;
          }
        })();
        return inFlightSessions;
      },
      getSession: (sessionId: string) => {
        const cacheKey = `chat_session_${sessionId}`;
        const cached = apiCache.get<{ id: string; title: string; created_at: string; updated_at: string; messages: Array<{ id: string; session_id: string; role: 'user' | 'assistant'; content: string; created_at: string }> }>(cacheKey, 300_000);
        if (cached) return Promise.resolve(cached);
        return request<{ id: string; title: string; created_at: string; updated_at: string; messages: Array<{ id: string; session_id: string; role: 'user' | 'assistant'; content: string; created_at: string }> }>(`/chat/${sessionId}`).then((res) => {
          apiCache.set(cacheKey, res);
          return res;
        });
      },
      invalidateSession: (sessionId: string) => {
        apiCache.delete(`chat_session_${sessionId}`);
      },
      deleteSession: (sessionId: string) => {
        apiCache.delete('chat_sessions');
        apiCache.delete(`chat_session_${sessionId}`);
        return request<{ message: string; deleted_session_id: string }>(`/chat/${sessionId}`, {
          method: 'DELETE',
        });
      },
    }
  ),

  quizzes: {
    generate: () =>
      request<{
        quiz: Quiz | null;
        message: string;
        already_existed: boolean;
      }>('/quizzes/generate', { method: 'POST' }),
    getToday: async () => {
      if (IS_MOCK_API) {
        const m = await import('../mocks/adaptiveFixtures');
        return m.getMockTodayQuiz();
      }
      return request<Quiz | null>('/quizzes/today');
    },
    get: (id: string) => request<Quiz>(`/quizzes/${id}`),
    submit: async (id: string, answers: AnswerTelemetryPayload[]) => {
      if (IS_MOCK_API) {
        const m = await import('../mocks/adaptiveFixtures');
        return m.getMockQuizSubmitResult(answers);
      }
      const res = await request<QuizSubmitResult>(`/quizzes/${id}/submit`, {
        method: 'POST',
        body: JSON.stringify({ answers }),
      });
      invalidateAppCaches();
      return res;
    },
    stageAnswer: (quizId: string, questionId: string, answer: string) =>
      request<StageAnswerResponse>(`/quizzes/${quizId}/stage-answer`, {
        method: 'POST',
        body: JSON.stringify({ question_id: questionId, answer }),
      }),
    history: (limit = 20, offset = 0) =>
      request<{ items: QuizHistoryItem[]; total: number }>(`/quizzes/history?limit=${limit}&offset=${offset}`),
  },

  examPractice: {
    generate: async (data: ExamPracticeGenerateRequest) => {
      if (IS_MOCK_API) {
        const m = await import('../mocks/adaptiveFixtures');
        return m.getMockExamPractice(data);
      }
      return request<ExamPractice>('/exam-practice/generate', {
        method: 'POST',
        body: JSON.stringify(data),
      });
    },
    get: (id: string) => request<ExamPractice>(`/exam-practice/${id}`),
    submit: async (id: string, answers: AnswerTelemetryPayload[]) => {
      if (IS_MOCK_API) {
        const m = await import('../mocks/adaptiveFixtures');
        return m.getMockExamSubmitResult(answers);
      }
      const res = await request<ExamPracticeResult>(`/exam-practice/${id}/submit`, {
        method: 'POST',
        body: JSON.stringify({ answers }),
      });
      invalidateAppCaches();
      return res;
    },
    stageAnswer: (practiceId: string, questionId: string, answer: string) => {
      if (IS_MOCK_API) {
        return Promise.resolve({ question_id: questionId, status: 'staged' });
      }
      return request<StageAnswerResponse>(`/exam-practice/${practiceId}/stage-answer`, {
        method: 'POST',
        body: JSON.stringify({ question_id: questionId, answer }),
      });
    },
    history: (limit = 20, offset = 0) =>
      request<{ items: ExamPracticeHistoryItem[]; total: number }>(`/exam-practice/history?limit=${limit}&offset=${offset}`),
    available: async (subjectId: string) => {
      if (IS_MOCK_API) {
        const m = await import('../mocks/adaptiveFixtures');
        return m.getMockExamAvailability(subjectId);
      }
      return request<ExamPracticeAvailability>(`/exam-practice/subjects/${subjectId}/available`);
    },
    weakTopics: (subjectId?: string) =>
      request<{ items: ExamPracticeWeakTopic[]; total: number }>(`/exam-practice/weak-topics${subjectId ? `?subject_id=${subjectId}` : ''}`),
  },

  dailyTasks: {
    generate: async () => {
      inFlightTodayTask = null;
      return request<DailyTaskGenerateResponse>('/daily-tasks/generate', { method: 'POST' });
    },
    getToday: async (): Promise<DailyTask | null> => {
      if (IS_MOCK_API) {
        const m = await import('../mocks/adaptiveFixtures');
        return m.getMockDailyTask();
      }
      const cached = apiCache.get<DailyTask>('daily_today', 60_000);
      if (cached) return cached;
      if (inFlightTodayTask) return inFlightTodayTask;
      inFlightTodayTask = (async () => {
        try {
          const res = await request<DailyTask>('/daily-tasks/today');
          if (res) apiCache.set('daily_today', res);
          return res;
        } catch {
          return null;
        } finally {
          inFlightTodayTask = null;
        }
      })();
      return inFlightTodayTask;
    },
    list: (params?: { status?: string; limit?: number; offset?: number }) => {
      const q = new URLSearchParams();
      if (params?.status) q.append('status', params.status);
      if (params?.limit) q.append('limit', String(params.limit));
      if (params?.offset) q.append('offset', String(params.offset));
      const query = q.toString() ? `?${q.toString()}` : '';
      return request<DailyTaskListResponse>(`/daily-tasks${query}`);
    },
    complete: async (id: string) => {
      const res = await request<DailyTaskActionResponse>(`/daily-tasks/${id}/complete`, { method: 'POST' });
      invalidateAppCaches();
      return res;
    },
    generateVerification: async (id: string) => {
      if (IS_MOCK_API) {
        const m = await import('../mocks/adaptiveFixtures');
        return m.getMockDailyTaskVerificationQuiz();
      }
      return request<DailyTaskVerificationQuizResponse>(`/daily-tasks/${id}/verification/generate`, {
        method: 'POST',
      });
    },
    stageVerificationAnswer: (taskId: string, questionId: string, answer: string) => {
      if (IS_MOCK_API) {
        return Promise.resolve({ question_id: questionId, status: 'staged' });
      }
      return request<StageAnswerResponse>(`/daily-tasks/${taskId}/verification/stage-answer`, {
        method: 'POST',
        body: JSON.stringify({ question_id: questionId, answer }),
      });
    },
    submitVerification: async (id: string, answers: DailyTaskVerificationAnswer[]) => {
      if (IS_MOCK_API) {
        const m = await import('../mocks/adaptiveFixtures');
        return m.getMockDailyTaskVerificationResult(answers);
      }
      const res = await request<DailyTaskVerificationResult>(`/daily-tasks/${id}/verification/submit`, {
        method: 'POST',
        body: JSON.stringify({ answers }),
      });
      invalidateAppCaches();
      return res;
    },
    skip: async (id: string) => {
      const res = await request<DailyTaskActionResponse>(`/daily-tasks/${id}/skip`, { method: 'POST' });
      invalidateAppCaches();
      return res;
    },
  },

  subject: (id: string) => request(`/subjects/${id}`),
  materials: (id: string) => request(`/subjects/${id}/materials`),
  progress: {
    overview: () => {
      const cached = apiCache.get<ProgressOverview>('progress_overview', 60_000);
      if (cached) return Promise.resolve(cached);
      if (inFlightOverview) return inFlightOverview;
      inFlightOverview = (async () => {
        try {
          const res = await request<ProgressOverview>('/progress/overview');
          apiCache.set('progress_overview', res);
          return res;
        } finally {
          inFlightOverview = null;
        }
      })();
      return inFlightOverview;
    },
    subjects: () => {
      const cached = apiCache.get<{ items: SubjectProgressItem[]; total: number }>('progress_subjects', 60_000);
      if (cached) return Promise.resolve(cached);
      if (inFlightSubjectProgress) return inFlightSubjectProgress;
      inFlightSubjectProgress = (async () => {
        try {
          const res = await request<{ items: SubjectProgressItem[]; total: number }>('/progress/subjects');
          apiCache.set('progress_subjects', res);
          return res;
        } finally {
          inFlightSubjectProgress = null;
        }
      })();
      return inFlightSubjectProgress;
    },
    subject: (id: string) => {
      const cacheKey = `progress_subject_${id}`;
      const cached = apiCache.get<SubjectDetail>(cacheKey, 60_000);
      if (cached) return Promise.resolve(cached);
      return request<SubjectDetail>(`/progress/subjects/${id}`).then((res) => {
        apiCache.set(cacheKey, res);
        return res;
      });
    },
    topics: () => request<{ items: TopicProgressItem[]; total: number }>('/progress/topics'),
    weakTopics: () => request<{ items: WeakTopicItem[]; total: number }>('/progress/weak-topics'),
    recent: (limit = 20, offset = 0) => request<{ items: RecentActivityItem[]; total: number }>(`/progress/recent?limit=${limit}&offset=${offset}`),
    quizPerformance: () => request<QuizPerformance>('/progress/quiz-performance'),
    taskPerformance: () => request<TaskPerformance>('/progress/task-performance'),
  },
  adaptive: {
    features: async () => {
      if (IS_MOCK_API) {
        const m = await import('../mocks/adaptiveFixtures');
        return m.getMockAdaptiveFeatures();
      }
      return request<AdaptiveFeaturesResponse>('/adaptive/features');
    },
    next: () => request<AdaptiveNextResponse>('/adaptive/next'),
    recommendations: (limit = 3) =>
      request<AdaptiveRecommendationsResponse>(`/adaptive/recommendations?limit=${limit}`),
    studyPlan: (duration_days = 7) =>
      request<AdaptiveStudyPlan>(`/adaptive/study-plan?duration_days=${duration_days}`),
    mastery: async (subjectId: string, examDate?: string | null) => {
      if (IS_MOCK_API) {
        const m = await import('../mocks/adaptiveFixtures');
        return m.getMockMasterySummary(subjectId, examDate);
      }
      const q = new URLSearchParams({ subject_id: subjectId });
      if (examDate) q.append('exam_date', examDate);
      return request<MasterySummaryResponse>(`/adaptive/mastery?${q.toString()}`);
    },
    plan: async (subjectId: string, minutes?: number, examDate?: string | null) => {
      if (IS_MOCK_API) {
        const m = await import('../mocks/adaptiveFixtures');
        return m.getMockAdaptivePlan(subjectId, minutes ?? 45, examDate);
      }
      const q = new URLSearchParams({ subject_id: subjectId });
      if (minutes !== undefined) q.append('minutes', String(minutes));
      if (examDate) q.append('exam_date', examDate);
      return request<AdaptivePlanV2Response>(`/adaptive/plan?${q.toString()}`);
    },
    concepts: async (subjectId: string, examDate?: string | null) => {
      if (IS_MOCK_API) {
        const m = await import('../mocks/adaptiveFixtures');
        return m.getMockAdaptiveConcepts(subjectId, examDate);
      }
      const q = new URLSearchParams({ subject_id: subjectId });
      if (examDate) q.append('exam_date', examDate);
      return request<AdaptiveConceptsResponse>(`/adaptive/concepts?${q.toString()}`);
    },
  },
  tutor: {
    hint: async (payload: HintRequestPayload) => {
      if (IS_MOCK_API) {
        const m = await import('../mocks/adaptiveFixtures');
        return m.getMockHint(payload);
      }
      return request<HintResponse>('/tutor/hint', {
        method: 'POST',
        body: JSON.stringify(payload),
      });
    },
  },
  dashboard: {
    summary: () => {
      const cached = apiCache.get<DashboardSummaryResponse>('dashboard_summary', 60_000);
      if (cached) return Promise.resolve(cached);
      if (inFlightSummary) return inFlightSummary;
      inFlightSummary = (async () => {
        try {
          const res = await request<DashboardSummaryResponse>('/dashboard/summary');
          apiCache.set('dashboard_summary', res);
          return res;
        } finally {
          inFlightSummary = null;
        }
      })();
      return inFlightSummary;
    },
  },
  gamification: {
    badges: () => {
      const cached = apiCache.get<BadgesListResponse>('gamification_badges', 120_000);
      if (cached) return Promise.resolve(cached);
      if (inFlightBadges) return inFlightBadges;
      inFlightBadges = (async () => {
        try {
          const res = await request<BadgesListResponse>('/gamification/badges');
          apiCache.set('gamification_badges', res);
          return res;
        } finally {
          inFlightBadges = null;
        }
      })();
      return inFlightBadges;
    },
    pointHistory: (limit = 20, offset = 0) => {
      const cacheKey = `point_history_${limit}_${offset}`;
      const cached = apiCache.get<PointHistoryResponse>(cacheKey, 60_000);
      if (cached) return Promise.resolve(cached);
      return request<PointHistoryResponse>(`/gamification/point-history?limit=${limit}&offset=${offset}`).then((res) => {
        apiCache.set(cacheKey, res);
        return res;
      });
    },
  },
  leaderboard: (params?: { semester?: string; branch?: string; limit?: number }) => {
    const q = new URLSearchParams();
    if (params?.semester) q.append('semester', params.semester);
    if (params?.branch) q.append('branch', params.branch);
    if (params?.limit) q.append('limit', String(params.limit));
    const query = q.toString() ? `?${q.toString()}` : '';
    const cacheKey = `leaderboard_${query || 'default'}`;
    const cached = apiCache.get<LeaderboardResponse>(cacheKey, 60_000);
    if (cached) return Promise.resolve(cached);
    return request<LeaderboardResponse>(`/leaderboard${query}`).then((res) => {
      apiCache.set(cacheKey, res);
      return res;
    });
  },
  achievements: () => {
    const cached = apiCache.get<BadgesListResponse>('gamification_badges', 120_000);
    if (cached) return Promise.resolve(cached);
    return api.gamification.badges();
  },
  notifications: {
    list: (limit = 20) => {
      const cached = apiCache.get<NotificationListResponse>('notifications_list', 10_000);
      if (cached) return Promise.resolve(cached);
      return request<NotificationListResponse>(`/notifications?limit=${limit}`).then((res) => {
        apiCache.set('notifications_list', res);
        return res;
      });
    },
    markRead: (id: string) => {
      apiCache.delete('notifications_list');
      return request<{ status: string; id: string; is_read: boolean }>(`/notifications/${id}/read`, {
        method: 'PATCH',
      });
    },
    markAllRead: () => {
      apiCache.delete('notifications_list');
      return request<{ status: string; marked_read_count: number }>('/notifications/mark-all-read', {
        method: 'POST',
      });
    },
  },
};

export function downloadMaterial(title: string, url?: string) {
  if (url) { window.open(url, '_blank', 'noopener,noreferrer'); return; }
  const blob = new Blob([`KTU AI Study Material\n\n${title}\n\nThis download will be replaced by the production document endpoint when the backend is connected.`], { type: 'text/plain' });
  const href = URL.createObjectURL(blob);
  const a = document.createElement('a'); a.href = href; a.download = `${title.replace(/[^a-z0-9]+/gi, '-').toLowerCase()}.txt`; a.click(); URL.revokeObjectURL(href);
}
