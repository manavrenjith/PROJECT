import { useState, useEffect } from 'react';
import { Link, useParams, useNavigate } from 'react-router-dom';
import { Icon } from '../components/Icons';
import Page from '../components/Page';
import PageHeader from '../components/PageHeader';
import Breadcrumb from '../components/Breadcrumb';
import LoadingState from '../components/LoadingState';
import ErrorState from '../components/ErrorState';
import { api } from '../services/api';
import { useSubject } from '../hooks/useSubject';
import { isDevDemoMode, getDevDemoUnitTopics } from '../mocks/demoDashboard';
import type { SubjectTopicProgress } from '../types';

export default function Unit() {
  const { id, unit } = useParams<{ id: string; unit: string }>();
  const navigate = useNavigate();
  const { subject, loading: subjectLoading } = useSubject(id);

  const [topicsLoading, setTopicsLoading] = useState(false);
  const [topicsError, setTopicsError] = useState<string | null>(null);
  const [topics, setTopics] = useState<SubjectTopicProgress[]>([]);

  const unitNumber = unit || '1';
  const moduleName = `Module ${unitNumber}`;
  const subjectModules = (
    subject as { modules?: Array<{ module_number?: number; number?: number; title?: string }> } | null
  )?.modules;
  const moduleInfo = subjectModules?.find(
    (m) =>
      String(m.module_number ?? m.number ?? '') === String(unitNumber) ||
      String(m.title ?? '').toLowerCase().includes(moduleName.toLowerCase())
  );
  const moduleTitle = moduleInfo?.title || moduleName;

  useEffect(() => {
    if (!subject?.id) {
      setTopics([]);
      return;
    }
    if (import.meta.env.DEV && isDevDemoMode()) {
      setTopics(getDevDemoUnitTopics(subject.id, unitNumber));
      return;
    }
    let active = true;
    setTopicsLoading(true);
    setTopicsError(null);
    api.progress
      .subject(subject.id)
      .then((detail) => {
        if (!active) return;
        const list = detail?.topics || [];
        const filtered = list.filter((t) => {
          if (!t.module) return false;
          const mod = t.module.toLowerCase();
          return mod === moduleName.toLowerCase() || mod.includes(`module ${unitNumber}`) || mod === String(unitNumber);
        });
        setTopics(filtered);
      })
      .catch(() => {
        if (active) {
          setTopics([]);
          setTopicsError("Couldn't load module topics.");
        }
      })
      .finally(() => {
        if (active) setTopicsLoading(false);
      });
    return () => {
      active = false;
    };
  }, [subject?.id, unitNumber, moduleName]);

  if (subjectLoading || topicsLoading) {
    return <LoadingState message="Loading module..." subtext="Retrieving syllabus topics" />;
  }

  const subjectCode = subject?.code || 'Subject';
  const subjectName = subject?.name || 'KTU Syllabus';
  const assistantHref = `/assistant?topic=${encodeURIComponent(`Explain ${moduleTitle}`)}`;
  const practiceHref = `/practice?subject=${encodeURIComponent(subject?.id || '')}&module=${encodeURIComponent(moduleName)}`;

  return (
    <Page>
      <Breadcrumb
        items={[
          { label: 'Subjects', to: '/subjects' },
          { label: subjectCode, to: id ? `/subjects/${id}` : '/subjects' },
          { label: moduleName },
        ]}
      />
      <PageHeader
        eyebrow={subjectCode}
        title={moduleTitle}
        description={subjectName}
        actions={
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
            <button
              type="button"
              className="primary-btn"
              onClick={() => navigate(assistantHref)}
            >
              Study with assistant
            </button>
            <button
              type="button"
              className="outline-btn"
              onClick={() => navigate(practiceHref)}
            >
              Practice this module
            </button>
          </div>
        }
      />

      {topicsError ? (
        <ErrorState thing="module topics" onRetry={() => navigate(0)} />
      ) : topics.length > 0 ? (
        <section className="unit-topics-card" aria-label="Module topics">
          {topics.map((t) => {
            const studied = (t.activity_count ?? 0) > 0;
            const subtitleParts: string[] = [];
            if (studied) {
              subtitleParts.push(
                `${t.activity_count} ${t.activity_count === 1 ? 'activity' : 'activities'}`
              );
              if (t.average_quiz_percentage != null) {
                subtitleParts.push(`${Math.round(t.average_quiz_percentage)}% accuracy`);
              }
            } else {
              subtitleParts.push('Not started');
            }
            return (
              <Link
                key={t.topic}
                to={`/assistant?topic=${encodeURIComponent(t.topic)}`}
                className="unit-topic-row"
              >
                <span
                  className={`unit-topic-status ${studied ? 'is-studied' : 'is-unstudied'}`}
                  aria-label={studied ? 'Studied' : 'Not started'}
                >
                  <Icon name={studied ? 'checkMark' : 'circle'} size={16} />
                </span>
                <span className="unit-topic-info">
                  <span className="unit-topic-title">{t.topic}</span>
                  <span className="unit-topic-sub">{subtitleParts.join(' · ')}</span>
                </span>
                <span className="unit-topic-link-label">Ask assistant</span>
                <Icon name="chevronRight" size={16} className="unit-topic-chevron" />
              </Link>
            );
          })}
        </section>
      ) : (
        <section className="unit-empty-card">
          <p className="unit-empty-text">Topics for this module aren't available yet.</p>
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
            <button
              type="button"
              className="primary-btn"
              onClick={() => navigate(assistantHref)}
            >
              Study with assistant
            </button>
            <button
              type="button"
              className="outline-btn"
              onClick={() => navigate(practiceHref)}
            >
              Practice this module
            </button>
          </div>
        </section>
      )}
    </Page>
  );
}
