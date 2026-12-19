import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../../services/api';
import { Icon } from '../../components/Icons';
import Page from '../../components/Page';
import Segmented from '../../components/Segmented';
import ErrorState from '../../components/ErrorState';
import type {
  RAGOverview,
  RAGQueryItem,
  RAGFailuresResponse,
  RAGSubjectCoverageItem,
  RAGDocumentCoverageResponse,
  RAGLatencyResponse,
  RAGCoverageResponse,
  RAGBenchmarkItem,
  RAGBenchmarkRunResponse,
} from '../../types';

type TabKey = 'overview' | 'queries' | 'failures' | 'coverage' | 'documents' | 'benchmarks';

export default function AdminRagAnalytics() {
  const navigate = useNavigate();
  const [activeTab, setActiveTab] = useState<TabKey>('overview');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Data states
  const [overview, setOverview] = useState<RAGOverview | null>(null);
  const [latency, setLatency] = useState<RAGLatencyResponse | null>(null);
  const [queries, setQueries] = useState<RAGQueryItem[]>([]);
  const [queryTotal, setQueryTotal] = useState(0);
  const [queryFilter, setQueryFilter] = useState<string>('ALL');
  const [failures, setFailures] = useState<RAGFailuresResponse | null>(null);
  const [coverage, setCoverage] = useState<RAGCoverageResponse | null>(null);
  const [docCoverage, setDocCoverage] = useState<RAGDocumentCoverageResponse | null>(null);
  const [benchmarks, setBenchmarks] = useState<RAGBenchmarkItem[]>([]);
  const [benchmarkRun, setBenchmarkRun] = useState<RAGBenchmarkRunResponse | null>(null);
  const [runningBenchmark, setRunningBenchmark] = useState(false);

  // New benchmark item form
  const [newQuestion, setNewQuestion] = useState('');
  const [newSubject, setNewSubject] = useState('');
  const [newModule, setNewModule] = useState('');
  const [newTopic, setNewTopic] = useState('');
  const [savingBenchmark, setSavingBenchmark] = useState(false);

  useEffect(() => {
    loadAllData();
  }, []);

  async function loadAllData() {
    setLoading(true);
    setError(null);
    try {
      const [ov, lat, qRes, failRes, covRes, docRes, benchRes] = await Promise.all([
        api.admin.getRAGOverview().catch(() => null),
        api.admin.getRAGLatency().catch(() => null),
        api.admin.getRAGQueries({ limit: 50 }).catch(() => ({ items: [], total: 0, limit: 50, offset: 0 })),
        api.admin.getRAGFailures().catch(() => null),
        api.admin.getRAGCoverage().catch(() => null),
        api.admin.getRAGDocuments({ limit: 20 }).catch(() => null),
        api.admin.getRAGBenchmarks().catch(() => []),
      ]);
      setOverview(ov);
      setLatency(lat);
      setQueries(qRes.items || []);
      setQueryTotal(qRes.total || 0);
      setFailures(failRes);
      setCoverage(covRes);
      setDocCoverage(docRes);
      setBenchmarks(Array.isArray(benchRes) ? benchRes : []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load RAG analytics');
    } finally {
      setLoading(false);
    }
  }

  async function handleFilterQueries(status: string) {
    setQueryFilter(status);
    try {
      const qRes = await api.admin.getRAGQueries({
        limit: 50,
        grounding_status: status === 'ALL' ? undefined : status,
      });
      setQueries(qRes.items || []);
      setQueryTotal(qRes.total || 0);
    } catch (err) {
      console.error('Failed to filter queries:', err);
    }
  }

  async function handleRunBenchmarks() {
    setRunningBenchmark(true);
    try {
      const res = await api.admin.runRAGBenchmarks({ limit: 10 });
      setBenchmarkRun(res);
    } catch (err) {
      alert(err instanceof Error ? err.message : 'Benchmark run failed');
    } finally {
      setRunningBenchmark(false);
    }
  }

  async function handleCreateBenchmark(e: React.FormEvent) {
    e.preventDefault();
    if (!newQuestion.trim()) return;
    setSavingBenchmark(true);
    try {
      await api.admin.createRAGBenchmark({
        question: newQuestion.trim(),
        expected_subject_code: newSubject.trim() || undefined,
        expected_module: newModule.trim() || undefined,
        expected_topic: newTopic.trim() || undefined,
        category: 'ACADEMIC_EVAL',
        difficulty: 'MEDIUM',
      });
      setNewQuestion('');
      setNewSubject('');
      setNewModule('');
      setNewTopic('');
      const updated = await api.admin.getRAGBenchmarks();
      setBenchmarks(updated || []);
      alert('Benchmark evaluation item added successfully.');
    } catch (err) {
      alert(err instanceof Error ? err.message : 'Failed to create benchmark item');
    } finally {
      setSavingBenchmark(false);
    }
  }

  const getStatusBadge = (status: string) => {
    switch (status) {
      case 'GROUNDED':
        return <span style={{ background: 'var(--tint)', color: 'var(--success)', padding: '3px 8px', borderRadius: 6, fontSize: 11, fontWeight: 700, display: 'inline-flex', alignItems: 'center', gap: 4 }}><Icon name="check" size={12} /> GROUNDED</span>;
      case 'INSUFFICIENT_CONTEXT':
        return <span style={{ background: 'var(--warning-subtle)', color: 'var(--warning)', padding: '3px 8px', borderRadius: 6, fontSize: 11, fontWeight: 700, display: 'inline-flex', alignItems: 'center', gap: 4 }}><Icon name="alert" size={12} /> INSUFFICIENT</span>;
      case 'REJECTED':
        return <span style={{ background: 'var(--danger-subtle)', color: 'var(--danger)', padding: '3px 8px', borderRadius: 6, fontSize: 11, fontWeight: 700, display: 'inline-flex', alignItems: 'center', gap: 4 }}><Icon name="close" size={12} /> REJECTED</span>;
      default:
        return <span style={{ background: 'var(--tint)', color: 'var(--ink)', padding: '3px 8px', borderRadius: 6, fontSize: 12, fontWeight: 700 }}>{status}</span>;
    }
  };

  return (
    <Page wide>
      <div className="page-heading">
        <div>
          <span className="eyebrow">OBSERVABILITY & INTELLIGENCE</span>
          <h1>RAG Quality & Evaluation</h1>
          <p>Deterministic retrieval metrics, strict grounding observability, failure analytics, and benchmark execution.</p>
        </div>
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
          <button className="outline-btn" onClick={() => navigate('/admin')}>
            <Icon name="chevronLeft" size={16} />
            <span>Admin Console</span>
          </button>
          <button className="primary-btn" onClick={loadAllData} disabled={loading}>
            <Icon name="refresh" size={16} />
            <span>{loading ? 'Refreshing...' : 'Refresh Metrics'}</span>
          </button>
        </div>
      </div>

      {error ? (
        <ErrorState thing="RAG analytics" onRetry={loadAllData} />
      ) : (
        <>

      {/* Navigation Tabs */}
      <div style={{ marginBottom: 24 }}>
        <Segmented<TabKey>
          ariaLabel="RAG analytics sections"
          value={activeTab}
          onChange={setActiveTab}
          options={[
            { value: 'overview', label: 'Overview & Latency' },
            { value: 'queries', label: 'Query History' },
            { value: 'failures', label: 'Failure Diagnostics' },
            { value: 'coverage', label: 'Subject & Topic Coverage' },
            { value: 'documents', label: 'Document Utilization' },
            { value: 'benchmarks', label: 'Controlled Benchmarks' },
          ]}
        />
      </div>

      {/* 1. OVERVIEW & LATENCY TAB */}
      {activeTab === 'overview' && (
        <div>
          {/* Key KPI Cards */}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: 16, marginBottom: 24 }}>
            <div className="metric-card">
              <span style={{ fontSize: 12, color: 'var(--muted)', fontWeight: 600 }}>Total Evaluated Queries</span>
              <b style={{ fontSize: 32, margin: '8px 0 4px', color: 'var(--ink)' }}>
                {overview?.total_evaluated_queries ?? 0}
              </b>
              <small style={{ color: 'var(--ink)' }}>Deterministic audit logs</small>
            </div>

            <div className="metric-card">
              <span style={{ fontSize: 12, color: 'var(--muted)', fontWeight: 600 }}>Grounded Queries</span>
              <b style={{ fontSize: 32, margin: '8px 0 4px', color: 'var(--ink)' }}>
                {overview?.grounded_queries ?? 0}
              </b>
              <small style={{ color: 'var(--success)', display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                <Icon name="check" size={13} />
                <span>{overview?.total_evaluated_queries ? ((overview.grounded_queries / overview.total_evaluated_queries) * 100).toFixed(1) : 0}% grounded rate</span>
              </small>
            </div>

            <div className="metric-card">
              <span style={{ fontSize: 12, color: 'var(--muted)', fontWeight: 600 }}>Insufficient Context</span>
              <b style={{ fontSize: 32, margin: '8px 0 4px', color: 'var(--ink)' }}>
                {overview?.insufficient_context_queries ?? 0}
              </b>
              <small style={{ color: 'var(--warning)', display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                <Icon name="alert" size={13} />
                <span>Sub-threshold relevance</span>
              </small>
            </div>

            <div className="metric-card">
              <span style={{ fontSize: 12, color: 'var(--muted)', fontWeight: 600 }}>Avg Top Retrieval Score</span>
              <b style={{ fontSize: 32, margin: '8px 0 4px', color: 'var(--ink)' }}>
                {(overview?.average_top_retrieval_score ?? 0).toFixed(3)}
              </b>
              <small style={{ color: 'var(--muted)' }}>Hybrid fused confidence</small>
            </div>

            <div className="metric-card">
              <span style={{ fontSize: 12, color: 'var(--muted)', fontWeight: 600 }}>Avg Retrieval Latency</span>
              <b style={{ fontSize: 32, margin: '8px 0 4px', color: 'var(--ink)' }}>
                {(overview?.average_retrieval_latency_ms ?? 0).toFixed(1)} <span style={{ fontSize: 14 }}>ms</span>
              </b>
              <small style={{ color: 'var(--muted)' }}>Dense + BM25 search</small>
            </div>

            <div className="metric-card">
              <span style={{ fontSize: 12, color: 'var(--muted)', fontWeight: 600 }}>Avg LLM Latency</span>
              <b style={{ fontSize: 32, margin: '8px 0 4px', color: 'var(--ink)' }}>
                {(overview?.average_llm_latency_ms ?? 0).toFixed(0)} <span style={{ fontSize: 14 }}>ms</span>
              </b>
              <small style={{ color: 'var(--muted)' }}>Strict grounded generation</small>
            </div>
          </div>

          {/* Latency Percentiles Section */}
          {latency && (
            <div style={{ background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 16, padding: 20, marginBottom: 24 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
                <div>
                  <h3 style={{ margin: 0, fontSize: 16 }}>Latency Profile & Percentiles</h3>
                  <small style={{ color: 'var(--muted)' }}>Calculated over {latency.sample_count} evaluated requests</small>
                </div>
              </div>
              <div style={{ overflowX: 'auto' }}>
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
                  <thead>
                    <tr style={{ borderBottom: '1px solid var(--line)', color: 'var(--muted)', textAlign: 'left' }}>
                      <th style={{ padding: '8px 12px' }}>Stage</th>
                      <th style={{ padding: '8px 12px' }}>Average</th>
                      <th style={{ padding: '8px 12px' }}>Min</th>
                      <th style={{ padding: '8px 12px' }}>p50 (Median)</th>
                      <th style={{ padding: '8px 12px' }}>p95</th>
                      <th style={{ padding: '8px 12px' }}>Max</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr style={{ borderBottom: '1px solid var(--line)' }}>
                      <td style={{ padding: '10px 12px', fontWeight: 600 }}>Hybrid Retrieval</td>
                      <td style={{ padding: '10px 12px' }}>{latency.retrieval_latency.average.toFixed(1)} ms</td>
                      <td style={{ padding: '10px 12px' }}>{latency.retrieval_latency.min.toFixed(1)} ms</td>
                      <td style={{ padding: '10px 12px', color: 'var(--ink)', fontWeight: 600 }}>{latency.retrieval_latency.p50.toFixed(1)} ms</td>
                      <td style={{ padding: '10px 12px', color: 'var(--warning)' }}>{latency.retrieval_latency.p95.toFixed(1)} ms (Slow tail)</td>
                      <td style={{ padding: '10px 12px' }}>{latency.retrieval_latency.max.toFixed(1)} ms</td>
                    </tr>
                    <tr style={{ borderBottom: '1px solid var(--line)' }}>
                      <td style={{ padding: '10px 12px', fontWeight: 600 }}>LLM Generation</td>
                      <td style={{ padding: '10px 12px' }}>{latency.llm_latency.average.toFixed(1)} ms</td>
                      <td style={{ padding: '10px 12px' }}>{latency.llm_latency.min.toFixed(1)} ms</td>
                      <td style={{ padding: '10px 12px', color: 'var(--ink)', fontWeight: 600 }}>{latency.llm_latency.p50.toFixed(1)} ms</td>
                      <td style={{ padding: '10px 12px', color: 'var(--warning)' }}>{latency.llm_latency.p95.toFixed(1)} ms (Slow tail)</td>
                      <td style={{ padding: '10px 12px' }}>{latency.llm_latency.max.toFixed(1)} ms</td>
                    </tr>
                    <tr>
                      <td style={{ padding: '10px 12px', fontWeight: 700 }}>Total Request End-to-End</td>
                      <td style={{ padding: '10px 12px', fontWeight: 700 }}>{latency.total_latency.average.toFixed(1)} ms</td>
                      <td style={{ padding: '10px 12px' }}>{latency.total_latency.min.toFixed(1)} ms</td>
                      <td style={{ padding: '10px 12px', color: 'var(--success)', fontWeight: 700 }}>{latency.total_latency.p50.toFixed(1)} ms (Fast)</td>
                      <td style={{ padding: '10px 12px', color: 'var(--warning)', fontWeight: 700 }}>{latency.total_latency.p95.toFixed(1)} ms (Slow)</td>
                      <td style={{ padding: '10px 12px' }}>{latency.total_latency.max.toFixed(1)} ms</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {/* 2. RECENT QUERIES TAB */}
      {activeTab === 'queries' && (
        <div style={{ background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 16, padding: 20 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16, flexWrap: 'wrap', gap: 10 }}>
            <div>
              <h3 style={{ margin: 0, fontSize: 16 }}>Evaluated Student Queries ({queryTotal})</h3>
              <small style={{ color: 'var(--muted)' }}>Persistent audit log with latencies, scores, and chunk citations</small>
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {['ALL', 'GROUNDED', 'INSUFFICIENT_CONTEXT', 'REJECTED'].map((st) => (
                <button
                  key={st}
                  onClick={() => handleFilterQueries(st)}
                  style={{
                    padding: '4px 10px',
                    borderRadius: 8,
                    fontSize: 11,
                    fontWeight: 600,
                    cursor: 'pointer',
                    border: queryFilter === st ? '1px solid var(--ink)' : '1px solid var(--line)',
                    background: queryFilter === st ? 'var(--tint)' : 'transparent',
                    color: queryFilter === st ? 'var(--ink)' : 'var(--muted)',
                  }}
                >
                  {st}
                </button>
              ))}
            </div>
          </div>

          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
              <thead>
                <tr style={{ borderBottom: '1px solid var(--line)', color: 'var(--muted)', textAlign: 'left' }}>
                  <th style={{ padding: '8px 12px' }}>Status</th>
                  <th style={{ padding: '8px 12px' }}>Query</th>
                  <th style={{ padding: '8px 12px' }}>Top Score</th>
                  <th style={{ padding: '8px 12px' }}>Chunks / Citations</th>
                  <th style={{ padding: '8px 12px' }}>Total Latency</th>
                  <th style={{ padding: '8px 12px' }}>Recorded At</th>
                </tr>
              </thead>
              <tbody>
                {queries.length === 0 ? (
                  <tr>
                    <td colSpan={6} style={{ padding: 20, textAlign: 'center', color: 'var(--muted)' }}>
                      No evaluation query records found.
                    </td>
                  </tr>
                ) : (
                  queries.map((q) => (
                    <tr key={q.id} style={{ borderBottom: '1px solid var(--line)' }}>
                      <td style={{ padding: '10px 12px' }}>{getStatusBadge(q.grounding_status)}</td>
                      <td style={{ padding: '10px 12px', maxWidth: 300, fontWeight: 500 }}>
                        <div style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={q.query}>
                          {q.query}
                        </div>
                      </td>
                      <td style={{ padding: '10px 12px' }}>
                        {q.top_score !== null && q.top_score !== undefined ? q.top_score.toFixed(3) : '—'}
                      </td>
                      <td style={{ padding: '10px 12px' }}>
                        <span>{q.retrieved_chunk_count} chunks</span>
                        <span style={{ color: 'var(--muted)', marginLeft: 6 }}>({q.citation_count} cited)</span>
                      </td>
                      <td style={{ padding: '10px 12px' }}>
                        {q.total_latency_ms !== null && q.total_latency_ms !== undefined ? `${q.total_latency_ms.toFixed(0)} ms` : '—'}
                      </td>
                      <td style={{ padding: '10px 12px', color: 'var(--muted)', fontSize: 12 }}>
                        {new Date(q.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* 3. FAILURE DIAGNOSTICS TAB */}
      {activeTab === 'failures' && failures && (() => {
        const rejectedList = Array.isArray(failures.frequently_rejected_queries) ? failures.frequently_rejected_queries : [];
        const insufficientList = Array.isArray(failures.insufficient_context_queries) ? failures.insufficient_context_queries : [];
        const lowScoreList = Array.isArray(failures.low_scoring_queries) ? failures.low_scoring_queries : [];
        const weakSubjList = Array.isArray(failures.weak_coverage_subjects) ? failures.weak_coverage_subjects : [];
        return (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(340px, 100%), 1fr))', gap: 16 }}>
          {/* Frequently Rejected Queries */}
          <div style={{ background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 16, padding: 20 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 14 }}>
              <Icon name="target" size={18} />
              <h3 style={{ margin: 0, fontSize: 15 }}>Frequently Rejected Queries</h3>
            </div>
            {rejectedList.length === 0 ? (
              <p style={{ color: 'var(--muted)', fontSize: 13 }}>No repeated rejection patterns detected.</p>
            ) : (
              <div style={{ display: 'grid', gap: 8 }}>
                {rejectedList.map((item, idx) => (
                  <div key={idx} style={{ padding: '8px 12px', background: 'var(--bg)', borderRadius: 8, border: '1px solid var(--line)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <span style={{ fontSize: 13, fontWeight: 500 }}>{item.query}</span>
                    <span style={{ fontSize: 11, background: 'var(--danger-subtle)', color: 'var(--danger)', padding: '2px 8px', borderRadius: 999, fontWeight: 700 }}>
                      {item.count}x
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Insufficient Context Queries */}
          <div style={{ background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 16, padding: 20 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 14 }}>
              <Icon name="help" size={18} />
              <h3 style={{ margin: 0, fontSize: 15 }}>Queries with Insufficient Context</h3>
            </div>
            {insufficientList.length === 0 ? (
              <p style={{ color: 'var(--muted)', fontSize: 13 }}>No queries flagged for insufficient context.</p>
            ) : (
              <div style={{ display: 'grid', gap: 8 }}>
                {insufficientList.map((item, idx) => (
                  <div key={idx} style={{ padding: '8px 12px', background: 'var(--bg)', borderRadius: 8, border: '1px solid var(--line)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <span style={{ fontSize: 13, fontWeight: 500 }}>{item.query}</span>
                    <span style={{ fontSize: 11, background: 'var(--warning-subtle)', color: 'var(--warning)', padding: '2px 8px', borderRadius: 999, fontWeight: 700 }}>
                      {item.count}x
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Low Scoring Retrieval Patterns */}
          <div style={{ background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 16, padding: 20 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 14 }}>
              <Icon name="clock" size={18} />
              <h3 style={{ margin: 0, fontSize: 15 }}>Low-Scoring Query Requests</h3>
            </div>
            {lowScoreList.length === 0 ? (
              <p style={{ color: 'var(--muted)', fontSize: 13 }}>No low-scoring query events recorded.</p>
            ) : (
              <div style={{ display: 'grid', gap: 8 }}>
                {lowScoreList.map((item, idx) => (
                  <div key={idx} style={{ padding: '8px 12px', background: 'var(--bg)', borderRadius: 8, border: '1px solid var(--line)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <span style={{ fontSize: 13, fontWeight: 500 }}>{item.query}</span>
                    <span style={{ fontSize: 12, color: 'var(--muted)', fontWeight: 600 }}>
                      Score: {item.top_score.toFixed(2)}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Weak Subject Retrieval Coverage */}
          <div style={{ background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 16, padding: 20 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 14 }}>
              <Icon name="subjects" size={18} />
              <h3 style={{ margin: 0, fontSize: 15 }}>Weak Retrieval Coverage by Subject</h3>
            </div>
            {weakSubjList.length === 0 ? (
              <p style={{ color: 'var(--muted)', fontSize: 13 }}>All subjects have acceptable retrieval coverage.</p>
            ) : (
              <div style={{ display: 'grid', gap: 8 }}>
                {weakSubjList.map((item, idx) => (
                  <div key={idx} style={{ padding: '8px 12px', background: 'var(--bg)', borderRadius: 8, border: '1px solid var(--line)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <span style={{ fontSize: 13, fontWeight: 600 }}>{item.subject_code || 'Unspecified Subject'}</span>
                    <span style={{ fontSize: 12, color: 'var(--danger)', fontWeight: 700 }}>
                      {(item.failure_rate * 100).toFixed(0)}% insufficient
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
        );
      })()}

      {/* 4. SUBJECT & TOPIC COVERAGE TAB */}
      {activeTab === 'coverage' && coverage && (
        <div>
          {/* Subject Level Coverage */}
          <div style={{ background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 16, padding: 20, marginBottom: 24 }}>
            <h3 style={{ margin: '0 0 16px', fontSize: 16 }}>Subject Academic Coverage</h3>
            <div style={{ overflowX: 'auto' }}>
              <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
                <thead>
                  <tr style={{ borderBottom: '1px solid var(--line)', color: 'var(--muted)', textAlign: 'left' }}>
                    <th style={{ padding: '8px 12px' }}>Code</th>
                    <th style={{ padding: '8px 12px' }}>Subject Name</th>
                    <th style={{ padding: '8px 12px' }}>Ready Documents</th>
                    <th style={{ padding: '8px 12px' }}>Total Chunks</th>
                    <th style={{ padding: '8px 12px' }}>Queries</th>
                    <th style={{ padding: '8px 12px' }}>Grounding Rate</th>
                  </tr>
                </thead>
                <tbody>
                  {(Array.isArray(coverage.subjects) ? coverage.subjects : []).map((s) => (
                    <tr key={s.subject_id} style={{ borderBottom: '1px solid var(--line)' }}>
                      <td style={{ padding: '10px 12px', fontWeight: 700, color: 'var(--ink)' }}>{s.subject_code}</td>
                      <td style={{ padding: '10px 12px', fontWeight: 500 }}>{s.subject_name}</td>
                      <td style={{ padding: '10px 12px' }}>
                        <span style={{ color: 'var(--success)', fontWeight: 600 }}>{s.ready_documents}</span>
                        <span style={{ color: 'var(--muted)' }}> / {s.total_documents}</span>
                      </td>
                      <td style={{ padding: '10px 12px' }}>{s.total_chunks}</td>
                      <td style={{ padding: '10px 12px' }}>{s.evaluated_queries}</td>
                      <td style={{ padding: '10px 12px' }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                          <div style={{ flex: 1, height: 6, background: 'var(--line)', borderRadius: 3, overflow: 'hidden' }}>
                            <div style={{ width: `${s.grounding_rate * 100}%`, height: '100%', background: s.grounding_rate > 0.6 ? 'var(--success)' : 'var(--warning)' }} />
                          </div>
                          <span style={{ fontSize: 12, fontWeight: 600, minWidth: 40 }}>
                            {(s.grounding_rate * 100).toFixed(0)}%
                          </span>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {/* STAIR Topic Level Coverage */}
          {Array.isArray(coverage.topics) && coverage.topics.length > 0 && (
            <div style={{ background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 16, padding: 20 }}>
              <h3 style={{ margin: '0 0 16px', fontSize: 16 }}>STAIR Metadata Topic Coverage</h3>
              <div style={{ overflowX: 'auto' }}>
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
                  <thead>
                    <tr style={{ borderBottom: '1px solid var(--line)', color: 'var(--muted)', textAlign: 'left' }}>
                      <th style={{ padding: '8px 12px' }}>Module</th>
                      <th style={{ padding: '8px 12px' }}>Topic</th>
                      <th style={{ padding: '8px 12px' }}>Total Queries</th>
                      <th style={{ padding: '8px 12px' }}>Grounded</th>
                      <th style={{ padding: '8px 12px' }}>Insufficient</th>
                    </tr>
                  </thead>
                  <tbody>
                    {coverage.topics.map((t, idx) => (
                      <tr key={idx} style={{ borderBottom: '1px solid var(--line)' }}>
                        <td style={{ padding: '10px 12px', fontWeight: 600 }}>{t.module || '—'}</td>
                        <td style={{ padding: '10px 12px' }}>{t.topic || '—'}</td>
                        <td style={{ padding: '10px 12px' }}>{t.query_count}</td>
                        <td style={{ padding: '10px 12px', color: 'var(--success)', fontWeight: 600 }}>{t.grounded_count}</td>
                        <td style={{ padding: '10px 12px', color: 'var(--warning)', fontWeight: 600 }}>{t.insufficient_count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {/* 5. DOCUMENT UTILIZATION TAB */}
      {activeTab === 'documents' && docCoverage && (() => {
        const topDocs = Array.isArray(docCoverage.top_retrieved_documents) ? docCoverage.top_retrieved_documents : [];
        const neverDocs = Array.isArray(docCoverage.never_retrieved_documents) ? docCoverage.never_retrieved_documents : [];
        return (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(360px, 100%), 1fr))', gap: 16 }}>
          {/* Top Retrieved Documents */}
          <div style={{ background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 16, padding: 20 }}>
            <h3 style={{ margin: '0 0 14px', fontSize: 16 }}>Top Retrieved Documents</h3>
            <div style={{ display: 'grid', gap: 10 }}>
              {topDocs.length === 0 ? (
                <p style={{ color: 'var(--muted)', fontSize: 13 }}>No documents retrieved in evaluated requests yet.</p>
              ) : (
                topDocs.map((d) => (
                  <div key={d.document_id} style={{ padding: '10px 14px', background: 'var(--bg)', borderRadius: 10, border: '1px solid var(--line)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <div>
                      <b style={{ fontSize: 13 }}>{d.title}</b>
                      <div style={{ fontSize: 11, color: 'var(--muted)', marginTop: 2 }}>{d.subject_code || 'General'}</div>
                    </div>
                    <span style={{ fontSize: 12, background: 'var(--tint)', color: 'var(--ink)', padding: '3px 8px', borderRadius: 999, fontWeight: 700 }}>
                      {d.retrieval_count} hits
                    </span>
                  </div>
                ))
              )}
            </div>
          </div>

          {/* Never Retrieved Documents */}
          <div style={{ background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 16, padding: 20 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 }}>
              <h3 style={{ margin: 0, fontSize: 16 }}>Never Retrieved Documents</h3>
              <span style={{ fontSize: 12, color: 'var(--muted)' }}>{docCoverage.never_retrieved_count} unused</span>
            </div>
            <div style={{ display: 'grid', gap: 10 }}>
              {neverDocs.length === 0 ? (
                <p style={{ color: 'var(--muted)', fontSize: 13 }}>All documents have had at least one retrieval event.</p>
              ) : (
                neverDocs.map((d) => (
                  <div key={d.document_id} style={{ padding: '10px 14px', background: 'var(--bg)', borderRadius: 10, border: '1px solid var(--line)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <div>
                      <b style={{ fontSize: 13 }}>{d.title}</b>
                      <div style={{ fontSize: 11, color: 'var(--muted)', marginTop: 2 }}>{d.subject_code || 'General'}</div>
                    </div>
                    <span style={{ fontSize: 11, background: 'var(--line)', color: 'var(--muted)', padding: '2px 8px', borderRadius: 6, fontWeight: 600 }}>
                      0 hits
                    </span>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
        );
      })()}

      {/* 6. CONTROLLED BENCHMARKS TAB */}
      {activeTab === 'benchmarks' && (
        <div>
          {/* Top Run Action & Info */}
          <div style={{ background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 16, padding: 20, marginBottom: 24, display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 16 }}>
            <div>
              <h3 style={{ margin: 0, fontSize: 16 }}>Controlled RAG Benchmark Suite</h3>
              <p style={{ margin: '4px 0 0', fontSize: 13, color: 'var(--muted)' }}>
                Execute controlled test queries against live hybrid retrieval to measure sufficiency, latency, and subject matches without fabricating unsupported accuracy percentages.
              </p>
            </div>
            <button
              className="primary-btn"
              onClick={handleRunBenchmarks}
              disabled={runningBenchmark || benchmarks.length === 0}
              style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '10px 20px' }}
            >
              <Icon name="play" size={16} />
              <span>{runningBenchmark ? 'Evaluating Retrieval...' : `Run Benchmark (${benchmarks.length} Items)`}</span>
            </button>
          </div>

          {/* Live Run Results */}
          {benchmarkRun && (
            <div style={{ background: 'var(--tint)', border: '1px solid var(--line)', borderRadius: 16, padding: 20, marginBottom: 24 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <Icon name="check" size={18} />
                  <h3 style={{ margin: 0, fontSize: 16 }}>Benchmark Run Results</h3>
                </div>
                <span style={{ fontSize: 12, color: 'var(--muted)' }}>{benchmarkRun.note}</span>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 12, marginBottom: 16 }}>
                <div style={{ background: 'var(--panel)', padding: 12, borderRadius: 10, border: '1px solid var(--line)' }}>
                  <small style={{ color: 'var(--muted)' }}>Evaluated Items</small>
                  <b style={{ display: 'block', fontSize: 22, marginTop: 4 }}>{benchmarkRun.total_evaluated}</b>
                </div>
                <div style={{ background: 'var(--panel)', padding: 12, borderRadius: 10, border: '1px solid var(--line)' }}>
                  <small style={{ color: 'var(--muted)' }}>Sufficient Retrieval</small>
                  <b style={{ display: 'block', fontSize: 22, marginTop: 4, color: 'var(--success)' }}>{benchmarkRun.sufficient_retrieval_count}</b>
                </div>
                <div style={{ background: 'var(--panel)', padding: 12, borderRadius: 10, border: '1px solid var(--line)' }}>
                  <small style={{ color: 'var(--muted)' }}>Subject Matches</small>
                  <b style={{ display: 'block', fontSize: 22, marginTop: 4, color: 'var(--ink)' }}>{benchmarkRun.subject_match_count}</b>
                </div>
                <div style={{ background: 'var(--panel)', padding: 12, borderRadius: 10, border: '1px solid var(--line)' }}>
                  <small style={{ color: 'var(--muted)' }}>Avg Top Score</small>
                  <b style={{ display: 'block', fontSize: 22, marginTop: 4 }}>{benchmarkRun.average_score.toFixed(3)}</b>
                </div>
                <div style={{ background: 'var(--panel)', padding: 12, borderRadius: 10, border: '1px solid var(--line)' }}>
                  <small style={{ color: 'var(--muted)' }}>Avg Latency</small>
                  <b style={{ display: 'block', fontSize: 22, marginTop: 4 }}>{benchmarkRun.average_retrieval_latency_ms.toFixed(1)} ms</b>
                </div>
              </div>

              {/* Per-Item Results */}
              <div style={{ overflowX: 'auto' }}>
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
                  <thead>
                    <tr style={{ borderBottom: '1px solid var(--line)', color: 'var(--muted)', textAlign: 'left' }}>
                      <th style={{ padding: '8px 10px' }}>Question</th>
                      <th style={{ padding: '8px 10px' }}>Expected Subject</th>
                      <th style={{ padding: '8px 10px' }}>Retrieved Subjects</th>
                      <th style={{ padding: '8px 10px' }}>Top Score</th>
                      <th style={{ padding: '8px 10px' }}>Grounding Status</th>
                      <th style={{ padding: '8px 10px' }}>Latency</th>
                    </tr>
                  </thead>
                  <tbody>
                    {benchmarkRun.results.map((res, idx) => (
                      <tr key={idx} style={{ borderBottom: '1px solid var(--line)' }}>
                        <td style={{ padding: '8px 10px', fontWeight: 500 }}>{res.question}</td>
                        <td style={{ padding: '8px 10px' }}>{res.expected_subject || '—'}</td>
                        <td style={{ padding: '8px 10px' }}>
                          {res.retrieved_subjects.length > 0 ? res.retrieved_subjects.join(', ') : 'None'}
                        </td>
                        <td style={{ padding: '8px 10px' }}>{res.top_score.toFixed(3)}</td>
                        <td style={{ padding: '8px 10px' }}>{getStatusBadge(res.grounding_status)}</td>
                        <td style={{ padding: '8px 10px' }}>{res.retrieval_latency_ms.toFixed(1)} ms</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Benchmark Items List & Add Form */}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(360px, 100%), 1fr))', gap: 16 }}>
            {/* List */}
            <div style={{ background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 16, padding: 20 }}>
              <h3 style={{ margin: '0 0 14px', fontSize: 16 }}>Benchmark Reference Items ({benchmarks.length})</h3>
              <div style={{ display: 'grid', gap: 10, maxHeight: 400, overflowY: 'auto' }}>
                {benchmarks.length === 0 ? (
                  <p style={{ color: 'var(--muted)', fontSize: 13 }}>No benchmark items added yet.</p>
                ) : (
                  benchmarks.map((b) => (
                    <div key={b.id} style={{ padding: '10px 14px', background: 'var(--bg)', borderRadius: 10, border: '1px solid var(--line)' }}>
                      <b style={{ fontSize: 13 }}>{b.question}</b>
                      <div style={{ display: 'flex', gap: 10, marginTop: 4, fontSize: 11, color: 'var(--muted)' }}>
                        <span>Subject: {b.expected_subject_code || 'Any'}</span>
                        {b.expected_module && <span>Module: {b.expected_module}</span>}
                        {b.expected_topic && <span>Topic: {b.expected_topic}</span>}
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>

            {/* Add Form */}
            <div style={{ background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 16, padding: 20 }}>
              <h3 style={{ margin: '0 0 14px', fontSize: 16 }}>Add Benchmark Reference Item</h3>
              <form onSubmit={handleCreateBenchmark} style={{ display: 'grid', gap: 12 }}>
                <div>
                  <label style={{ display: 'block', fontSize: 12, color: 'var(--muted)', marginBottom: 4 }}>Question</label>
                  <input
                    type="text"
                    className="input-field"
                    placeholder="e.g. Explain the Four's of Safety"
                    value={newQuestion}
                    onChange={(e) => setNewQuestion(e.target.value)}
                    required
                    style={{ width: '100%' }}
                  />
                </div>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                  <div>
                    <label style={{ display: 'block', fontSize: 12, color: 'var(--muted)', marginBottom: 4 }}>Expected Subject Code</label>
                    <input
                      type="text"
                      className="input-field"
                      placeholder="e.g. CST201"
                      value={newSubject}
                      onChange={(e) => setNewSubject(e.target.value)}
                      style={{ width: '100%' }}
                    />
                  </div>
                  <div>
                    <label style={{ display: 'block', fontSize: 12, color: 'var(--muted)', marginBottom: 4 }}>Expected Module</label>
                    <input
                      type="text"
                      className="input-field"
                      placeholder="e.g. Module 1"
                      value={newModule}
                      onChange={(e) => setNewModule(e.target.value)}
                      style={{ width: '100%' }}
                    />
                  </div>
                </div>
                <div>
                  <label style={{ display: 'block', fontSize: 12, color: 'var(--muted)', marginBottom: 4 }}>Expected Topic</label>
                  <input
                    type="text"
                    className="input-field"
                    placeholder="e.g. Four's of Safety"
                    value={newTopic}
                    onChange={(e) => setNewTopic(e.target.value)}
                    style={{ width: '100%' }}
                  />
                </div>
                <button
                  type="submit"
                  className="primary-btn"
                  disabled={savingBenchmark || !newQuestion.trim()}
                  style={{ marginTop: 6 }}
                >
                  {savingBenchmark ? 'Adding Item...' : 'Save Benchmark Item'}
                </button>
              </form>
            </div>
          </div>
        </div>
      )}
        </>
      )}
    </Page>
  );
}
