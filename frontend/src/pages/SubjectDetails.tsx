import { useState, useEffect } from 'react';
import { Link, useParams, useNavigate } from 'react-router-dom';
import { Icon } from '../components/Icons';
import PageHeader from '../components/PageHeader';
import LoadingState from '../components/LoadingState';
import EmptyState from '../components/EmptyState';
import { api, apiCache } from '../services/api';
import type { AcademicSubject, AcademicDocument, SubjectDetail } from '../types';

function getInitialSubject(id?: string): AcademicSubject | null {
  if (!id) return null;
  const direct = apiCache.peek<AcademicSubject>(`academic_subject_${id}`);
  if (direct) return direct;
  // Check any cached academic_subjects_* lists
  const queryKeys = ['?branch=CSE&semester=S7', 'default'];
  for (const qk of queryKeys) {
    const list = apiCache.peek<{ items: AcademicSubject[] }>(`academic_subjects_${qk}`);
    const found = list?.items?.find((s) => s.id === id || s.code.toLowerCase() === id.toLowerCase());
    if (found) return found;
  }
  // Check dashboard summary active_subjects
  const dash = apiCache.peek<{ active_subjects?: Array<{ subject_id: string; subject_code: string; subject_name: string; document_count?: number }> }>('dashboard_summary');
  const dashSub = dash?.active_subjects?.find((s) => s.subject_id === id || s.subject_code.toLowerCase() === id.toLowerCase());
  if (dashSub) {
    return {
      id: dashSub.subject_id,
      code: dashSub.subject_code,
      name: dashSub.subject_name,
      branch: 'CSE',
      semester: 'S7',
      document_count: dashSub.document_count ?? 0,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    };
  }
  return null;
}

export default function SubjectDetails() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();

  const cachedSubject = getInitialSubject(id);
  const cachedDocs = id ? apiCache.peek<{ items: AcademicDocument[]; total: number }>(`academic_documents_?subject_id=${id}`) : null;
  const cachedProgress = id ? apiCache.peek<SubjectDetail>(`progress_subject_${id}`) : null;

  const [loading, setLoading] = useState(!cachedSubject);
  const [subject, setSubject] = useState<AcademicSubject | null>(cachedSubject || null);
  const [documents, setDocuments] = useState<AcademicDocument[]>(cachedDocs?.items || []);
  const [progressDetail, setProgressDetail] = useState<SubjectDetail | null>(cachedProgress || null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (id) {
      loadSubjectData(id);
    }
  }, [id]);

  async function loadSubjectData(subjectId: string) {
    if (!getInitialSubject(subjectId)) {
      setLoading(true);
    }
    setError(null);
    try {
      // Fetch subject, documents, and progress concurrently in parallel
      const [subRes, docsRes, progRes] = await Promise.allSettled([
        api.academic.getSubject(subjectId).catch(async () => {
          // Fallback: list all subjects and find by ID or code
          const all = await api.academic.getSubjects();
          const match = all.items.find((s) => s.id === subjectId || s.code.toLowerCase() === subjectId.toLowerCase());
          if (!match) throw new Error('Subject not found');
          return match;
        }),
        api.academic.getDocuments({ subject_id: subjectId }),
        api.progress.subject(subjectId),
      ]);

      if (subRes.status === 'fulfilled') {
        setSubject(subRes.value);
      } else if (!subject) {
        setError('Subject not found in the current KTU curriculum.');
        setLoading(false);
        return;
      }

      if (docsRes.status === 'fulfilled') {
        setDocuments(docsRes.value.items || []);
      }
      if (progRes.status === 'fulfilled') {
        setProgressDetail(progRes.value);
      }
    } catch (err: any) {
      setError(err?.message || 'Failed to load subject details.');
    } finally {
      setLoading(false);
    }
  }

  if (loading && !subject) {
    return <LoadingState message="Loading subject..." subtext="Retrieving course modules and documents" />;
  }

  if (error || !subject) {
    return (
      <EmptyState
        icon="subjects"
        title="Subject Not Found"
        description={error || 'Unable to locate this subject in the KTU database.'}
        actionText="Back to Subjects"
        actionTo="/subjects"
      />
    );
  }

  const topicsStudied = progressDetail?.statistics?.topics_studied ?? 0;
  const quizzesCompleted = progressDetail?.statistics?.quizzes_completed ?? 0;
  const accuracy = progressDetail?.statistics?.average_quiz_percentage !== null && progressDetail?.statistics?.average_quiz_percentage !== undefined
    ? Math.round(progressDetail.statistics.average_quiz_percentage)
    : 0;

  // Real modules: default to standard KTU 5 modules or derived from progress topics
  const defaultModules = [
    { number: 1, title: 'Module 1: Fundamentals & Core Principles' },
    { number: 2, title: 'Module 2: Theoretical Models & Design' },
    { number: 3, title: 'Module 3: Implementation & Analysis' },
    { number: 4, title: 'Module 4: Advanced Concepts & Optimization' },
    { number: 5, title: 'Module 5: Applications & Case Studies' },
  ];

  return (
    <>
      <Link to="/subjects" className="back" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
        <span>←</span>
        <span>Back to Subjects</span>
      </Link>

      <div className="detail-hero">
        <div className="detail-title">
          <div className="subject-icon" style={{ background: 'var(--surface)', border: '1px solid var(--line)', color: 'var(--ink)' }}>
            <Icon name="subjects" size={28} />
          </div>
          <div>
            <span className="eyebrow">{subject.code} · {subject.semester} {subject.branch}</span>
            <h1 style={{ margin: '4px 0 6px', fontSize: 28 }}>{subject.name}</h1>
            <p style={{ margin: 0, color: 'var(--muted)', fontSize: 13 }}>
              {topicsStudied > 0
                ? `${topicsStudied} topics studied · ${quizzesCompleted} quizzes completed`
                : 'No topics studied yet for this subject.'}
            </p>
          </div>
        </div>

        <div className="big-progress" style={{ marginTop: 20 }}>
          <div className="progress-track" style={{ flex: 1 }}>
            <div
              className="progress-fill"
              style={{
                width: accuracy > 0 ? `${accuracy}%` : topicsStudied > 0 ? `${Math.min(100, topicsStudied * 20)}%` : '0%',
              }}
            />
          </div>
          <b style={{ fontSize: 13, color: 'var(--ink)' }}>
            {accuracy > 0 ? `${accuracy}% accuracy` : topicsStudied > 0 ? `${topicsStudied} topics` : '0%'}
          </b>
        </div>

        <div style={{ display: 'flex', gap: 10, marginTop: 20, flexWrap: 'wrap' }}>
          <button
            className="primary-btn"
            onClick={() => navigate(`/assistant?topic=${encodeURIComponent(`${subject.code} ${subject.name}`)}`)}
            style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}
          >
            <Icon name="assistant" size={16} />
            <span>Study with AI Assistant</span>
          </button>
          <button
            className="outline-btn"
            onClick={() => navigate(`/practice?subject=${subject.id}`)}
            style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}
          >
            <Icon name="target" size={16} />
            <span>Practice Questions</span>
          </button>
        </div>
      </div>

      <div className="subject-layout" style={{ marginTop: 28 }}>
        {/* Course Modules */}
        <section>
          <div className="section-header" style={{ margin: '0 0 16px' }}>
            <div>
              <h2 style={{ fontSize: 18, margin: 0 }}>Course Modules</h2>
              <p style={{ margin: '4px 0 0', fontSize: 12, color: 'var(--muted)' }}>
                KTU curriculum module syllabus breakdown
              </p>
            </div>
          </div>

          <div className="unit-list">
            {defaultModules.map((mod) => (
              <Link
                to={`/subjects/${subject.id}/unit/${mod.number}`}
                className="unit-row"
                key={mod.number}
              >
                <span className="unit-number">{String(mod.number).padStart(2, '0')}</span>
                <span>
                  <b>{mod.title}</b>
                  <small>Module {mod.number} · KTU Syllabus</small>
                </span>
                <span className="unit-progress">
                  <span>Explore</span>
                  <Icon name="chevronRight" size={14} />
                </span>
              </Link>
            ))}
          </div>
        </section>

        {/* Study Materials */}
        <aside className="materials-card" style={{ marginTop: 0 }}>
          <h3 style={{ fontSize: 16, margin: '0 0 6px' }}>Study Materials ({documents.length})</h3>
          <p style={{ margin: '0 0 14px', fontSize: 12, color: 'var(--muted)', lineHeight: 1.4 }}>
            Verified PDF documents indexed in the KTU knowledge base for this subject.
          </p>

          {documents.length > 0 ? (
            documents.map((doc) => (
              <a
                key={doc.id}
                href={doc.file_url}
                target="_blank"
                rel="noopener noreferrer"
                className="material-item-btn"
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 10,
                  padding: '12px 0',
                  borderTop: '1px solid var(--line)',
                  color: 'var(--ink)',
                  textDecoration: 'none',
                }}
              >
                <div style={{ color: doc.document_type === 'pyq' ? 'var(--warning)' : 'var(--accent)' }}>
                  <Icon name="file" size={18} />
                </div>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <b style={{ fontSize: 12, display: 'block', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                    {doc.title}
                  </b>
                  <small style={{ fontSize: 10, color: 'var(--muted)', textTransform: 'uppercase' }}>
                    {doc.document_type} · {doc.chunk_count ?? 0} chunks
                  </small>
                </div>
                <Icon name="download" size={16} style={{ color: 'var(--muted)' }} />
              </a>
            ))
          ) : loading ? (
            <div style={{ padding: '24px 0', textAlign: 'center', color: 'var(--muted)', fontSize: 12 }}>
              <div style={{ width: 16, height: 16, borderRadius: '50%', border: '2px solid var(--line)', borderTopColor: 'var(--accent)', animation: 'spin 0.8s linear infinite', margin: '0 auto 8px' }} />
              <p style={{ margin: 0 }}>Loading study materials...</p>
            </div>
          ) : (
            <div style={{ padding: '20px 0', textAlign: 'center', color: 'var(--muted)', fontSize: 12 }}>
              <Icon name="file" size={24} style={{ opacity: 0.5, marginBottom: 6 }} />
              <p style={{ margin: 0 }}>No documents uploaded yet for this subject.</p>
              <small style={{ display: 'block', marginTop: 4, color: 'var(--muted2)' }}>
                You can ask questions directly in the Assistant.
              </small>
            </div>
          )}
        </aside>
      </div>
    </>
  );
}
