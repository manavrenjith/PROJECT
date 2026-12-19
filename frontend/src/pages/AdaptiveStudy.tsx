import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import MasteryDashboardPanel from '../components/adaptive/MasteryDashboardPanel';
import TodaysPlanPanel from '../components/adaptive/TodaysPlanPanel';
import ConceptMapPanel from '../components/adaptive/ConceptMapPanel';
import { Icon } from '../components/Icons';
import SubjectContext from '../components/SubjectContext';
import { useApp } from '../store/AppContext';
import { useAdaptiveFeatures } from '../hooks/useAdaptiveFeatures';
import { api, IS_MOCK_API } from '../services/api';
import { isNotFoundError } from '../services/adaptiveFeatures';
import { isDevDemoMode, getDevDemoScenario, getDevDemoData } from '../mocks/demoDashboard';
import {
  getMockSubjects,
  getMockMasterySummary,
  getMockAdaptivePlan,
  getMockAdaptiveConcepts,
  setMockScenario,
} from '../mocks/adaptiveFixtures';
import { readStoredExamDate, writeStoredExamDate } from '../utils/examDateStorage';
import { buildPracticeSearchParams } from '../utils/practiceLink';
import type {
  AcademicSubject,
  AdaptiveConceptsResponse,
  AdaptivePlanItemResponse,
  AdaptivePlanV2Response,
  ConceptViewItem,
  MasterySummaryResponse,
} from '../types';

export default function AdaptiveStudy() {
  const navigate = useNavigate();
  const { activeSubject, setActiveSubject } = useApp();
  const [subjects, setSubjects] = useState<AcademicSubject[]>([]);
  const [selectedSubjectId, setSelectedSubjectId] = useState<string>(() => activeSubject?.id || '');
  const [storedExamDate, setStoredExamDate] = useState<string | null>(null);
  const [storageWarning, setStorageWarning] = useState<string | null>(null);
  const [minutesBudget, setMinutesBudget] = useState<number>(45);

  const [mastery, setMastery] = useState<MasterySummaryResponse | null>(null);
  const [masteryLoading, setMasteryLoading] = useState(false);
  const [masteryError, setMasteryError] = useState<string | null>(null);

  const [plan, setPlan] = useState<AdaptivePlanV2Response | null>(null);
  const [planLoading, setPlanLoading] = useState(false);
  const [planError, setPlanError] = useState<string | null>(null);

  const [conceptsData, setConceptsData] = useState<AdaptiveConceptsResponse | null>(null);
  const [conceptsLoading, setConceptsLoading] = useState(false);
  const [conceptsError, setConceptsError] = useState<string | null>(null);

  const [mockScenario, setMockScenarioState] = useState<
    'ok' | 'empty' | 'insufficient_evidence' | 'no_weights' | 'fallback'
  >('ok');

  const features = useAdaptiveFeatures({ subjectId: selectedSubjectId || undefined, probeRead: true });

  useEffect(() => {
    setSelectedSubjectId(activeSubject?.id || '');
  }, [activeSubject?.id]);

  useEffect(() => {
    let cancelled = false;
    if (import.meta.env.DEV && isDevDemoMode()) {
      const demo = getDevDemoData();
      const demoList: AcademicSubject[] = demo.subjects.length
        ? demo.subjects.map((s) => ({
            id: s.subject_id,
            code: s.subject_code,
            name: s.subject_name,
            branch: s.branch || 'CSE',
            semester: s.semester || 'S3',
            description: null,
            document_count: 3,
            created_at: '2026-01-15T00:00:00Z',
            updated_at: '2026-01-15T00:00:00Z',
          }))
        : getMockSubjects().items;
      setSubjects(demoList);
      if (activeSubject?.id && demoList.some((s) => s.id === activeSubject.id)) {
        setSelectedSubjectId(activeSubject.id);
      } else if (!activeSubject?.id) {
        setSelectedSubjectId('');
      }
      return;
    }
    api.academic
      .getSubjects()
      .then((res) => {
        if (cancelled) return;
        const list = res.items || [];
        setSubjects(list);
        if (activeSubject?.id && list.some((s) => s.id === activeSubject.id)) {
          setSelectedSubjectId(activeSubject.id);
        } else if (!activeSubject?.id) {
          setSelectedSubjectId('');
        }
      })
      .catch(() => {
        if (!cancelled) setSubjects([]);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!selectedSubjectId) return;
    const stored = readStoredExamDate(selectedSubjectId);
    let resolved = stored.date;
    if (!resolved && import.meta.env.DEV && isDevDemoMode()) {
      resolved = getDevDemoData().examDatesBySubjectId[selectedSubjectId] || null;
    }
    setStoredExamDate(resolved);
    setStorageWarning(stored.storageOk ? null : 'Could not access browser storage; using session state.');
  }, [selectedSubjectId]);

  useEffect(() => {
    if (!selectedSubjectId) return;
    let cancelled = false;

    if (import.meta.env.DEV && isDevDemoMode()) {
      const sc = getDevDemoScenario();
      const targetMock =
        sc === 'empty'
          ? 'empty'
          : sc === 'early'
          ? 'insufficient_evidence'
          : 'ok';
      const matched = subjects.find((s) => s.id === selectedSubjectId) || activeSubject;
      const subjectMeta = matched ? { code: matched.code, name: matched.name } : undefined;
      setMockScenario(targetMock);
      setMockScenarioState(targetMock);
      setMastery(getMockMasterySummary(selectedSubjectId, storedExamDate, subjectMeta));
      setPlan(getMockAdaptivePlan(selectedSubjectId, minutesBudget, storedExamDate, subjectMeta));
      setConceptsData(getMockAdaptiveConcepts(selectedSubjectId, storedExamDate, subjectMeta));
      return;
    }

    if (features.mastery) {
      setMasteryLoading(true);
      setMasteryError(null);
      api.adaptive
        .mastery(selectedSubjectId, storedExamDate)
        .then((res) => {
          if (!cancelled) setMastery(res);
        })
        .catch((err) => {
          if (!cancelled && !isNotFoundError(err)) {
            setMasteryError(err?.message || 'Unable to load mastery summary.');
          }
        })
        .finally(() => {
          if (!cancelled) setMasteryLoading(false);
        });
    } else {
      setMastery(null);
    }

    if (features.plan) {
      setPlanLoading(true);
      setPlanError(null);
      api.adaptive
        .plan(selectedSubjectId, minutesBudget, storedExamDate)
        .then((res) => {
          if (!cancelled) setPlan(res);
        })
        .catch((err) => {
          if (!cancelled && !isNotFoundError(err)) {
            setPlanError(err?.message || 'Unable to load adaptive plan.');
          }
        })
        .finally(() => {
          if (!cancelled) setPlanLoading(false);
        });
    } else {
      setPlan(null);
    }

    if (features.concepts) {
      setConceptsLoading(true);
      setConceptsError(null);
      api.adaptive
        .concepts(selectedSubjectId, storedExamDate)
        .then((res) => {
          if (!cancelled) setConceptsData(res);
        })
        .catch((err) => {
          if (!cancelled && !isNotFoundError(err)) {
            setConceptsError(err?.message || 'Unable to load concept map.');
          }
        })
        .finally(() => {
          if (!cancelled) setConceptsLoading(false);
        });
    } else {
      setConceptsData(null);
    }

    return () => {
      cancelled = true;
    };
  }, [
    selectedSubjectId,
    storedExamDate,
    minutesBudget,
    features.mastery,
    features.plan,
    features.concepts,
    mockScenario,
  ]);

  function handleExamDateChange(nextDate: string | null) {
    setStoredExamDate(nextDate);
    if (!selectedSubjectId) return;
    const res = writeStoredExamDate(selectedSubjectId, nextDate);
    setStorageWarning(
      res.storageOk ? null : res.error || 'Could not persist exam date in browser storage.'
    );
  }

  function launchPractice(
    moduleLabel?: string | null,
    topicLabel?: string | null,
    conceptId?: string | null
  ) {
    const query = buildPracticeSearchParams({
      subjectId: selectedSubjectId,
      moduleLabel,
      topicLabel,
      conceptId,
      conceptTargetedEnabled: features.conceptTargetedPractice,
    });
    navigate(`/practice?${query}`);
  }

  async function handleMockScenarioChange(
    next: 'ok' | 'empty' | 'insufficient_evidence' | 'no_weights' | 'fallback'
  ) {
    if (!IS_MOCK_API) return;
    const m = await import('../mocks/adaptiveFixtures');
    m.setMockScenario(next);
    setMockScenarioState(next);
  }

  const demoAdaptiveActive = import.meta.env.DEV && isDevDemoMode();
  const anyEnabled = features.mastery || features.plan || features.concepts || demoAdaptiveActive;
  const hasSelectedSubject = Boolean(selectedSubjectId);

  return (
    <div className="adaptive-page">
      <div className="page-heading">
        <div>
          <span className="eyebrow">ADAPTIVE MASTERY &amp; SCHEDULER</span>
          <h1>Exam Readiness &amp; Study Plan</h1>
          <p>
            Track projected exam performance, forgetting curves, and evidence-weighted study priorities.
          </p>
        </div>

        <div className="adaptive-header-actions">
          <SubjectContext
            subjects={subjects.map((s) => ({ id: s.id, code: s.code, name: s.name }))}
            onChange={(sub) => {
              setActiveSubject(sub);
              setSelectedSubjectId(sub?.id || '');
            }}
          />
          <Link to="/practice" className="outline-btn">
            <Icon name="target" size={15} /> Open Practice
          </Link>
        </div>
      </div>

      {!hasSelectedSubject ? (
        <div
          className="adaptive-card"
          style={{ textAlign: 'center', padding: '36px 20px' }}
          data-testid="adaptive-no-subject-prompt"
        >
          <h2 style={{ margin: '0 0 8px', fontSize: 18 }}>Choose a subject to view your study plan</h2>
          <p style={{ margin: 0, fontSize: 13, color: 'var(--muted)' }}>
            Select a subject from the picker above to see projected exam mastery, daily priorities, and concept recall.
          </p>
        </div>
      ) : (
        <>
          {IS_MOCK_API && (
            <div className="adaptive-mock-banner" role="region" aria-label="Offline preview mode controls">
              <div>
                <strong>OFFLINE PREVIEW MODE</strong> — Displaying offline preview data.
              </div>
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                {(['ok', 'empty', 'insufficient_evidence', 'no_weights', 'fallback'] as const).map((sc) => (
                  <button
                    key={sc}
                    type="button"
                    className={`adaptive-chip-btn ${mockScenario === sc ? 'active' : ''}`}
                    onClick={() => handleMockScenarioChange(sc)}
                  >
                    {sc}
                  </button>
                ))}
              </div>
            </div>
          )}

          {features.probedReadEndpoints && !anyEnabled ? (
            <div className="adaptive-card" style={{ textAlign: 'center', padding: '36px 20px' }}>
              <h2 style={{ margin: '0 0 8px', fontSize: 18 }}>Adaptive Mastery Is Not Enabled</h2>
              <p style={{ margin: '0 0 18px', fontSize: 13, color: 'var(--muted)' }}>
                This workspace currently has adaptive mastery and study plan flags turned off.
              </p>
              <Link to="/progress" className="primary-btn">
                Return to Progress
              </Link>
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 28 }}>
              {(features.mastery || demoAdaptiveActive) && (
                <MasteryDashboardPanel
                  summary={mastery}
                  loading={masteryLoading}
                  error={masteryError}
                  storedExamDate={storedExamDate}
                  storageWarning={storageWarning}
                  onExamDateChange={handleExamDateChange}
                  onStartPractice={() => launchPractice()}
                />
              )}

              {mockScenario !== 'empty' && (features.plan || demoAdaptiveActive) && (
                <TodaysPlanPanel
                  plan={plan}
                  loading={planLoading}
                  error={planError}
                  minutesBudget={minutesBudget}
                  onMinutesChange={setMinutesBudget}
                  onStartItem={(item: AdaptivePlanItemResponse) =>
                    launchPractice(item.module, item.display_name, item.concept_id)
                  }
                />
              )}

              {mockScenario !== 'empty' && (features.concepts || demoAdaptiveActive) && (
                <ConceptMapPanel
                  data={conceptsData}
                  loading={conceptsLoading}
                  error={conceptsError}
                  onStartConcept={(c: ConceptViewItem) =>
                    launchPractice(c.module, c.display_name, c.concept_id)
                  }
                />
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
