import { useState, useEffect } from 'react';
import { Link, useParams, useNavigate } from 'react-router-dom';
import { Icon } from '../components/Icons';
import LoadingState from '../components/LoadingState';
import { api } from '../services/api';
import type { AcademicSubject, AcademicDocument } from '../types';

export default function Unit() {
  const { id, unit } = useParams<{ id: string; unit: string }>();
  const navigate = useNavigate();

  const [loading, setLoading] = useState(true);
  const [subject, setSubject] = useState<AcademicSubject | null>(null);
  const [documents, setDocuments] = useState<AcademicDocument[]>([]);

  useEffect(() => {
    if (id) {
      loadData(id);
    }
  }, [id, unit]);

  async function loadData(subjectId: string) {
    setLoading(true);
    try {
      let sub: AcademicSubject | null = null;
      try {
        sub = await api.academic.getSubject(subjectId);
      } catch {
        const all = await api.academic.getSubjects();
        sub = all.items.find((s) => s.id === subjectId || s.code.toLowerCase() === subjectId.toLowerCase()) || null;
      }
      setSubject(sub);

      if (sub) {
        const docsRes = await api.academic.getDocuments({ subject_id: sub.id });
        setDocuments(docsRes.items || []);
      }
    } catch {
      // Graceful fallback
    } finally {
      setLoading(false);
    }
  }

  if (loading) {
    return <LoadingState message="Loading module..." subtext="Retrieving KTU curriculum objectives" />;
  }

  const moduleName = `Module ${unit || '1'}`;
  const subjectTitle = subject ? `${subject.code} — ${subject.name}` : 'Course Module';

  return (
    <>
      <Link to={id ? `/subjects/${id}` : '/subjects'} className="back" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
        <span>←</span>
        <span>Back to Subject</span>
      </Link>

      <div className="unit-detail">
        <div>
          <span className="eyebrow">{subject?.code || 'KTU SYLLABUS'} · {moduleName}</span>
          <h1 style={{ margin: '4px 0 6px' }}>{moduleName}: Core Curriculum</h1>
          <p style={{ margin: 0, color: 'var(--muted)', fontSize: 13 }}>
            {subjectTitle} · Verified academic study resources & knowledge checks.
          </p>
        </div>

        <div className="unit-actions">
          <button
            className="primary-btn"
            onClick={() =>
              navigate(
                `/assistant?topic=${encodeURIComponent(
                  `${subject?.code || ''} ${moduleName} key concepts and explanations`
                )}`
              )
            }
            style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}
          >
            <Icon name="assistant" size={16} />
            <span>Ask AI</span>
          </button>
          <button
            className="outline-btn"
            onClick={() =>
              navigate(
                `/practice?subject=${subject?.id || ''}&module=${encodeURIComponent(moduleName)}`
              )
            }
            style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}
          >
            <Icon name="target" size={16} />
            <span>Practice</span>
          </button>
        </div>
      </div>

      <div className="lesson-grid" style={{ marginTop: 24 }}>
        <section className="lesson-card">
          <h2 style={{ fontSize: 16, margin: '0 0 12px' }}>Curriculum Objectives</h2>
          <ul style={{ margin: 0, paddingLeft: 18, color: 'var(--muted)', fontSize: 13, lineHeight: 1.6 }}>
            <li>Master core theoretical foundations for {moduleName}.</li>
            <li>Study verified definitions, proofs, and diagrams from KTU syllabus.</li>
            <li>Solve recurring questions and previous year examination patterns.</li>
            <li>Validate conceptual clarity using instant AI Knowledge Checks.</li>
          </ul>
        </section>

        <section className="lesson-card">
          <h2 style={{ fontSize: 16, margin: '0 0 12px' }}>Subject Resources ({documents.length})</h2>
          {documents.length > 0 ? (
            documents.map((doc) => (
              <a
                key={doc.id}
                href={doc.file_url}
                target="_blank"
                rel="noopener noreferrer"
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
                <Icon name="file" size={16} style={{ color: 'var(--accent)' }} />
                <span style={{ flex: 1, fontSize: 12 }}>{doc.title}</span>
                <Icon name="download" size={15} style={{ color: 'var(--muted)' }} />
              </a>
            ))
          ) : (
            <p style={{ color: 'var(--muted)', fontSize: 12, margin: 0 }}>
              No PDF documents attached to this subject yet. You can study all topics directly via the AI Assistant.
            </p>
          )}
        </section>
      </div>
    </>
  );
}
