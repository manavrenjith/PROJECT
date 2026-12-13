import { useState, useEffect, useMemo, type CSSProperties } from 'react';
import { Link, useParams, useNavigate } from 'react-router-dom';
import { Icon } from '../components/Icons';
import Page from '../components/Page';
import PageHeader from '../components/PageHeader';
import Breadcrumb from '../components/Breadcrumb';
import LoadingState from '../components/LoadingState';
import EmptyState from '../components/EmptyState';
import { api, apiCache } from '../services/api';
import { isDevDemoMode, getDevDemoSubjectDetail } from '../mocks/demoDashboard';
import type { AcademicSubject, AcademicDocument, SubjectDetail } from '../types';

function getInitialSubject(id?: string): AcademicSubject | null {
  if (!id) return null;
  const direct = apiCache.peek<AcademicSubject>(`academic_subject_${id}`);
  if (direct && (direct.name || direct.code)) return direct;
  const queryKeys = ['?branch=CSE&semester=S7', 'default'];
  for (const qk of queryKeys) {
    const list = apiCache.peek<{ items: AcademicSubject[] }>(`academic_subjects_${qk}`);
    const found = list?.items?.find(
      (s) => s.id === id || s.code?.toLowerCase() === id.toLowerCase()
    );
    if (found && (found.name || found.code)) return found;
  }
  const dash = apiCache.peek<{
    active_subjects?: Array<{
      subject_id: string;
      subject_code: string;
      subject_name: string;
      document_count?: number;
    }>;
  }>('dashboard_summary');
  const dashSub = dash?.active_subjects?.find(
    (s) => s.subject_id === id || s.subject_code?.toLowerCase() === id.toLowerCase()
  );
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

  const demoEnabled = import.meta.env.DEV && isDevDemoMode();
  const demoDetail = demoEnabled ? getDevDemoSubjectDetail() : null;

  const cachedSubject = demoDetail?.subject || getInitialSubject(id);
  const cachedDocs = id
    ? apiCache.peek<{ items: AcademicDocument[]; total: number }>(
        `academic_documents_?subject_id=${id}`
      )
    : null;
  const cachedProgress = id ? apiCache.peek<SubjectDetail>(`progress_subject_${id}`) : null;

  const [loading, setLoading] = useState(!cachedSubject);
  const [subject, setSubject] = useState<AcademicSubject | null>(cachedSubject || null);
  const [documents, setDocuments] = useState<AcademicDocument[]>(
    demoDetail?.documents || cachedDocs?.items || []
  );
  const [progressDetail, setProgressDetail] = useState<SubjectDetail | null>(
    demoDetail?.detail || cachedProgress || null
  );
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (demoEnabled) return;
    if (id) {
      loadSubjectData(id);
    }
  }, [id, demoEnabled]);

  async function loadSubjectData(subjectId: string) {
    if (!getInitialSubject(subjectId)) {
      setLoading(true);
    }
    setError(null);
    try {
      const [subRes, docsRes, progRes] = await Promise.allSettled([
        api.academic
          .getSubject(subjectId)
          .then((res) => {
            if (res && (res.name || res.code)) return res;
            throw new Error('Incomplete subject payload');
          })
          .catch(async () => {
            const all = await api.academic.getSubjects();
            const match = all.items?.find(
              (s) => s.id === subjectId || s.code?.toLowerCase() === subjectId.toLowerCase()
            );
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

  // Real modules only: from subject.modules (if provided) or progressDetail.topics grouped by module
  const realModules = useMemo(() => {
    const rawMods = (subject as (AcademicSubject & { modules?: Array<{ module?: string; title?: string; topics?: string[] }> }) | null)?.modules;
    if (Array.isArray(rawMods) && rawMods.length > 0) {
      return rawMods.map((m, idx) => {
        const label = m.module || m.title || `Module ${idx + 1}`;
        const numMatch = label.match(/(\d+)/);
        const num = numMatch ? Number(numMatch[1]) : idx + 1;
        const subtitle =
          Array.isArray(m.topics) && m.topics.length > 0
            ? m.topics.slice(0, 3).join(' · ')
            : 'Syllabus module';
        return { number: num, title: label, subtitle };
      });
    }

    const topicList = progressDetail?.topics || [];
    if (topicList.length > 0) {
      const grouped = new Map<string, string[]>();
      for (const t of topicList) {
        const key = (t.module || 'Module 1').trim();
        if (!grouped.has(key)) grouped.set(key, []);
        grouped.get(key)!.push(t.topic);
      }
      return Array.from(grouped.entries()).map(([modLabel, topics], idx) => {
        const numMatch = modLabel.match(/(\d+)/);
        const num = numMatch ? Number(numMatch[1]) : idx + 1;
        return {
          number: num,
          title: modLabel,
          subtitle: topics.slice(0, 3).join(' · '),
        };
      });
    }

    return [];
  }, [subject, progressDetail]);

  if (loading && !subject) {
    return (
      <Page>
        <LoadingState message="Loading subject..." subtext="Retrieving course modules and documents" />
      </Page>
    );
  }

  if (error || !subject) {
    return (
      <Page>
        <EmptyState
          icon="subjects"
          title="Subject Not Found"
          description={error || 'Unable to locate this subject in the KTU database.'}
          actionText="Back to Subjects"
          actionTo="/subjects"
        />
      </Page>
    );
  }

  const displayName = subject.name?.trim() || 'Subject';
  const displayCode = subject.code?.trim() || 'KTU';
  const stats = progressDetail?.statistics as
    | (SubjectDetail['statistics'] & { topics_covered?: number; topics_total?: number })
    | undefined;
  const topicsCovered = stats?.topics_covered ?? stats?.topics_studied;
  const topicsTotal = stats?.topics_total;
  const hasTopicRatio =
    typeof topicsTotal === 'number' && topicsTotal > 0 && typeof topicsCovered === 'number';
  const pct = hasTopicRatio
    ? Math.round((Math.min(topicsTotal!, Math.max(0, topicsCovered!)) / topicsTotal!) * 100)
    : null;

  return (
    <Page>
      <Breadcrumb
        items={[
          { label: 'Subjects', to: '/subjects' },
          { label: displayCode },
        ]}
      />

      <PageHeader eyebrow={displayCode} title={displayName} />

      <section className="subject-summary-card">
        {pct !== null && (
          <div className="subject-summary-progress">
            <div className="home-subject-bar-track" aria-hidden="true">
              <div
                className="home-subject-bar-fill"
                style={{ '--bar-width': `${pct}%` } as CSSProperties}
              />
            </div>
            <span className="subject-summary-ratio">
              {topicsCovered}/{topicsTotal} topics · {pct}%
            </span>
          </div>
        )}
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
          <button
            type="button"
            className="primary-btn"
            onClick={() =>
              navigate(`/assistant?topic=${encodeURIComponent(`${displayCode} ${displayName}`)}`)
            }
          >
            Study with assistant
          </button>
          <button
            type="button"
            className="outline-btn"
            onClick={() => navigate(`/practice?subjectId=${subject.id}`)}
          >
            Practice questions
          </button>
        </div>
      </section>

      <section className="progress-section" aria-label="Course modules">
        <h3 className="progress-section-title">Modules</h3>
        {realModules.length > 0 ? (
          <div className="progress-card-list">
            {realModules.map((mod) => (
              <Link
                key={`${mod.number}-${mod.title}`}
                to={`/subjects/${subject.id}/unit/${mod.number}`}
                className="subject-module-row"
              >
                <span className="subject-module-num">
                  {String(mod.number).padStart(2, '0')}
                </span>
                <div className="subject-module-info">
                  <span className="subject-module-title">{mod.title}</span>
                  <span className="subject-module-sub">{mod.subtitle}</span>
                </div>
                <Icon name="chevronRight" size={16} style={{ color: 'var(--muted)', flexShrink: 0 }} />
              </Link>
            ))}
          </div>
        ) : (
          <div className="home-empty-box">
            <p>Syllabus modules aren&apos;t available for this subject yet.</p>
            <Link
              to={`/assistant?topic=${encodeURIComponent(`${displayCode} ${displayName}`)}`}
              className="outline-btn"
            >
              Ask the assistant about this subject
            </Link>
          </div>
        )}
      </section>

      <section className="progress-section" aria-label="Study materials">
        <h3 className="progress-section-title">Study materials</h3>
        {documents.length > 0 ? (
          <div className="progress-card-list">
            {documents.map((doc) => (
              <a
                key={doc.id}
                href={doc.file_url}
                target="_blank"
                rel="noopener noreferrer"
                className="subject-module-row"
              >
                <Icon name="file" size={18} style={{ color: 'var(--muted)', flexShrink: 0 }} />
                <div className="subject-module-info">
                  <span className="subject-module-title">{doc.title}</span>
                  <span className="subject-module-sub">
                    {doc.document_type.toUpperCase()} · {doc.chunk_count ?? 0} chunks
                  </span>
                </div>
                <Icon name="download" size={16} style={{ color: 'var(--muted)', flexShrink: 0 }} />
              </a>
            ))}
          </div>
        ) : (
          <p style={{ margin: 0, fontSize: 13, color: 'var(--muted)' }}>
            No study materials uploaded yet.
          </p>
        )}
      </section>
    </Page>
  );
}
