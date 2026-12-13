import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../../services/api';
import { Icon } from '../../components/Icons';
import Page from '../../components/Page';
import {
  formatSuccessRate,
  formatCount,
  formatSum,
  formatPercentRatio,
  formatFixed,
} from '../../utils/adminMetrics';
import type { AdminStats, ContentHealthResponse, RAGOverview } from '../../types';

export default function AdminDashboard() {
  const navigate = useNavigate();
  const [stats, setStats] = useState<AdminStats | null>(null);
  const [health, setHealth] = useState<ContentHealthResponse | null>(null);
  const [ragOverview, setRagOverview] = useState<RAGOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let isMounted = true;
    async function loadData() {
      try {
        const [statsData, healthData, ragData] = await Promise.all([
          api.admin.getStats(),
          api.admin.getContentHealth().catch(() => null),
          api.admin.getRAGOverview().catch(() => null),
        ]);
        if (isMounted) {
          setStats(statsData);
          setHealth(healthData);
          setRagOverview(ragData);
        }
      } catch (err) {
        if (isMounted) setError(err instanceof Error ? err.message : 'Failed to load dashboard data');
      } finally {
        if (isMounted) setLoading(false);
      }
    }
    loadData();
    return () => {
      isMounted = false;
    };
  }, []);

  const totalIssues = (health?.issues?.duplicate_candidates ?? 0) + (health?.issues?.outdated_candidates ?? 0);

  return (
    <Page wide>
      <div className="page-heading">
        <div>
          <span className="eyebrow">ADMINISTRATION</span>
          <h1>Admin Dashboard</h1>
          <p>Manage KTU academic curriculum, knowledge base health, and cloud-hosted PDF documents.</p>
        </div>
        <div style={{ display: 'flex', gap: 10 }}>
          <button className="outline-btn" onClick={() => navigate('/admin/rag')}>
            <Icon name="brain" size={16} />
            <span>RAG Intelligence</span>
          </button>
          <button className="outline-btn" onClick={() => navigate('/admin/subjects')}>
            <Icon name="subjects" size={16} />
            <span>Manage Subjects</span>
          </button>
          <button className="primary-btn" onClick={() => navigate('/admin/documents')}>
            <Icon name="file" size={16} />
            <span>Manage Documents</span>
          </button>
        </div>
      </div>

      {error && (
        <div style={{ padding: '12px 16px', background: 'var(--danger-subtle)', border: '1px solid var(--danger)', borderRadius: 12, color: 'var(--danger)', marginBottom: 20, fontSize: 13 }}>
          {error}
        </div>
      )}

      {/* Primary Metrics Grid */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 16, marginBottom: 24 }}>
        <div className="metric-card" style={{ cursor: 'pointer' }} onClick={() => navigate('/admin/subjects')}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span style={{ fontSize: 13, color: 'var(--muted)', fontWeight: 600 }}>Total Subjects</span>
            <div style={{ width: 34, height: 34, borderRadius: 10, background: 'var(--tint)', border: '1px solid var(--line)', display: 'grid', placeItems: 'center', color: 'var(--ink)' }}>
              <Icon name="subjects" size={18} />
            </div>
          </div>
          <b style={{ fontSize: 32, margin: '8px 0 4px' }}>{loading ? '...' : stats?.total_subjects ?? 0}</b>
          <small style={{ color: 'var(--muted)' }}>Active KTU curriculum courses</small>
        </div>

        <div className="metric-card" style={{ cursor: 'pointer' }} onClick={() => navigate('/admin/documents')}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span style={{ fontSize: 13, color: 'var(--muted)', fontWeight: 600 }}>Total Documents</span>
            <div style={{ width: 34, height: 34, borderRadius: 10, background: 'var(--tint)', border: '1px solid var(--line)', display: 'grid', placeItems: 'center', color: 'var(--ink)' }}>
              <Icon name="file" size={18} />
            </div>
          </div>
          <b style={{ fontSize: 32, margin: '8px 0 4px' }}>{loading ? '...' : stats?.total_documents ?? 0}</b>
          <small style={{ color: 'var(--muted)' }}>Cloud PDF objects stored</small>
        </div>

        <div className="metric-card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span style={{ fontSize: 13, color: 'var(--muted)', fontWeight: 600 }}>Lecture Notes</span>
            <div style={{ width: 34, height: 34, borderRadius: 10, background: 'var(--tint)', border: '1px solid var(--line)', display: 'grid', placeItems: 'center', color: 'var(--ink)' }}>
              <Icon name="book" size={18} />
            </div>
          </div>
          <b style={{ fontSize: 32, margin: '8px 0 4px' }}>{loading ? '...' : stats?.by_type?.notes ?? 0}</b>
          <small style={{ color: 'var(--muted)' }}>Module study materials</small>
        </div>

        <div className="metric-card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span style={{ fontSize: 13, color: 'var(--muted)', fontWeight: 600 }}>PYQ Papers</span>
            <div style={{ width: 34, height: 34, borderRadius: 10, background: 'var(--tint)', border: '1px solid var(--line)', display: 'grid', placeItems: 'center', color: 'var(--ink)' }}>
              <Icon name="target" size={18} />
            </div>
          </div>
          <b style={{ fontSize: 32, margin: '8px 0 4px' }}>{loading ? '...' : stats?.by_type?.pyq ?? 0}</b>
          <small style={{ color: 'var(--muted)' }}>Previous university questions</small>
        </div>
      </div>

      {/* Phase 7A: Knowledge Base Content Health Cards */}
      {health && (
        <div style={{ marginBottom: 24 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <Icon name="zap" size={16} />
              <h2 style={{ fontSize: 16, fontWeight: 700, margin: 0 }}>Academic Content Health & Vector Quality</h2>
            </div>
            <span style={{ fontSize: 12, color: 'var(--muted)' }}>
              Success Rate: <strong>{formatSuccessRate(health.summary?.processing_success_rate)}</strong>
            </span>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 16 }}>
            {/* Documents Readiness Status */}
            <div className="metric-card" style={{ background: 'var(--panel)', border: '1px solid var(--line)' }}>
              <span style={{ fontSize: 12, color: 'var(--muted)', fontWeight: 600, textTransform: 'uppercase' }}>Documents Health</span>
              {(() => {
                const completedVal = Number.isFinite(health.documents?.completed)
                  ? health.documents.completed
                  : Number.isFinite((health.documents as { ready?: number })?.ready)
                    ? (health.documents as { ready?: number }).ready
                    : null;
                return completedVal !== null ? (
                  <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, margin: '8px 0 4px' }}>
                    <b style={{ fontSize: 28, color: 'var(--success)' }}>{completedVal}</b>
                    <span style={{ fontSize: 13, color: 'var(--muted)' }}>
                      / {formatCount(health.documents?.total)} completed
                    </span>
                  </div>
                ) : null;
              })()}
              <div style={{ fontSize: 12, display: 'flex', gap: 12, marginTop: 4 }}>
                <span style={{ color: health.documents.processing > 0 ? 'var(--ink)' : 'var(--muted)' }}>
                  {health.documents.processing} processing
                </span>
                <span style={{ color: health.documents.failed > 0 ? 'var(--danger)' : 'var(--muted)' }}>
                  {health.documents.failed} failed
                </span>
              </div>
            </div>

            {/* Knowledge Chunks & Vector Index */}
            <div className="metric-card" style={{ background: 'var(--panel)', border: '1px solid var(--line)' }}>
              <span style={{ fontSize: 12, color: 'var(--muted)', fontWeight: 600, textTransform: 'uppercase' }}>Knowledge Chunks</span>
              <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, margin: '8px 0 4px' }}>
                <b style={{ fontSize: 28, color: 'var(--ink)' }}>{health.chunks.embedded}</b>
                <span style={{ fontSize: 13, color: 'var(--muted)' }}>/ {health.chunks.total} embedded</span>
              </div>
              <small style={{ color: 'var(--muted)' }}>
                {health.summary.documents_without_chunks} docs without chunks
              </small>
            </div>

            {/* Subjects Coverage */}
            <div className="metric-card" style={{ background: 'var(--panel)', border: '1px solid var(--line)' }}>
              <span style={{ fontSize: 12, color: 'var(--muted)', fontWeight: 600, textTransform: 'uppercase' }}>Subject Coverage</span>
              <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, margin: '8px 0 4px' }}>
                <b style={{ fontSize: 28, color: 'var(--ink)' }}>{health.subjects.with_content}</b>
                <span style={{ fontSize: 13, color: 'var(--muted)' }}>with content</span>
              </div>
              <small style={{ color: health.subjects.without_content > 0 ? 'var(--muted)' : 'var(--success)' }}>
                {health.subjects.without_content} empty subjects
              </small>
            </div>

            {/* Quality Issues / Attention */}
            <div
              className="metric-card"
              style={{
                background: totalIssues > 0 ? 'var(--warning-subtle)' : 'var(--panel)',
                border: totalIssues > 0 ? '1px solid var(--warning)' : '1px solid var(--line)',
                cursor: 'pointer',
              }}
              onClick={() => navigate('/admin/documents?quality=issues')}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: 12, color: totalIssues > 0 ? 'var(--warning)' : 'var(--muted)', fontWeight: 600, textTransform: 'uppercase' }}>
                  Issues & Candidates
                </span>
                {totalIssues > 0 && (
                  <span style={{ fontSize: 11, background: 'var(--warning)', color: 'var(--on-accent)', padding: '2px 8px', borderRadius: 999, fontWeight: 700 }}>
                    ATTENTION
                  </span>
                )}
              </div>
              <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, margin: '8px 0 4px' }}>
                <b style={{ fontSize: 28, color: totalIssues > 0 ? 'var(--warning)' : 'var(--success)' }}>
                  {totalIssues}
                </b>
                <span style={{ fontSize: 13, color: 'var(--muted)' }}>
                  {totalIssues === 0 ? 'Healthy · 0 flagged' : 'flagged items'}
                </span>
              </div>
              <div style={{ fontSize: 12, display: 'flex', gap: 10, marginTop: 4 }}>
                <span style={{ color: 'var(--muted)' }}>{health.issues.duplicate_candidates} duplicates</span>
                <span style={{ color: 'var(--muted)' }}>{health.issues.outdated_candidates} outdated</span>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Phase 7B: RAG Quality, Evaluation & Intelligence Section */}
      {ragOverview && (
        <div style={{ marginBottom: 24 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <Icon name="brain" size={16} />
              <h2 style={{ fontSize: 16, fontWeight: 700, margin: 0 }}>RAG Quality & Retrieval Intelligence</h2>
            </div>
            <button
              onClick={() => navigate('/admin/rag')}
              style={{
                background: 'transparent',
                border: 'none',
                color: 'var(--ink)',
                fontSize: 12,
                fontWeight: 600,
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                gap: 4,
              }}
            >
              <span>View RAG Analytics & Benchmarks</span>
              <Icon name="chevronRight" size={14} />
            </button>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: 16 }}>
            {/* Evaluated Queries */}
            <div
              className="metric-card"
              style={{ background: 'var(--panel)', border: '1px solid var(--line)', cursor: 'pointer' }}
              onClick={() => navigate('/admin/rag')}
            >
              <span style={{ fontSize: 12, color: 'var(--muted)', fontWeight: 600, textTransform: 'uppercase' }}>Evaluated Queries</span>
              <b style={{ fontSize: 28, margin: '8px 0 4px', color: 'var(--text)' }}>
                {formatCount(ragOverview.total_evaluated_queries)}
              </b>
              <small style={{ color: 'var(--ink)' }}>Audited requests</small>
            </div>

            {/* Grounded Queries */}
            <div
              className="metric-card"
              style={{ background: 'var(--panel)', border: '1px solid var(--line)', cursor: 'pointer' }}
              onClick={() => navigate('/admin/rag')}
            >
              <span style={{ fontSize: 12, color: 'var(--muted)', fontWeight: 600, textTransform: 'uppercase' }}>Grounded Queries</span>
              <b style={{ fontSize: 28, margin: '8px 0 4px', color: 'var(--success)' }}>
                {formatCount(ragOverview.grounded_queries)}
              </b>
              <small style={{ color: 'var(--success)' }}>
                {formatPercentRatio(ragOverview.grounded_queries, ragOverview.total_evaluated_queries)} grounded
              </small>
            </div>

            {/* Insufficient / Rejected */}
            <div
              className="metric-card"
              style={{ background: 'var(--panel)', border: '1px solid var(--line)', cursor: 'pointer' }}
              onClick={() => navigate('/admin/rag')}
            >
              <span style={{ fontSize: 12, color: 'var(--muted)', fontWeight: 600, textTransform: 'uppercase' }}>Insufficient / Rejected</span>
              <b style={{ fontSize: 28, margin: '8px 0 4px', color: 'var(--warning)' }}>
                {formatSum(ragOverview.insufficient_context_queries, ragOverview.rejected_queries)}
              </b>
              <small style={{ color: 'var(--muted)' }}>
                {formatCount(ragOverview.insufficient_context_queries)} insufficient · {formatCount(ragOverview.rejected_queries)} rejected
              </small>
            </div>

            {/* Avg Retrieval Latency */}
            <div className="metric-card" style={{ background: 'var(--panel)', border: '1px solid var(--line)' }}>
              <span style={{ fontSize: 12, color: 'var(--muted)', fontWeight: 600, textTransform: 'uppercase' }}>Avg Latency</span>
              <div style={{ display: 'flex', alignItems: 'baseline', gap: 6, margin: '8px 0 4px' }}>
                <b style={{ fontSize: 26, color: 'var(--ink)' }}>{formatFixed(ragOverview.average_retrieval_latency_ms, 0)}</b>
                <span style={{ fontSize: 12, color: 'var(--muted)' }}>ms search</span>
              </div>
              <small style={{ color: 'var(--muted)' }}>
                {formatFixed(ragOverview.average_llm_latency_ms, 0)} ms LLM
              </small>
            </div>

            {/* Avg Top Score */}
            <div className="metric-card" style={{ background: 'var(--panel)', border: '1px solid var(--line)' }}>
              <span style={{ fontSize: 12, color: 'var(--muted)', fontWeight: 600, textTransform: 'uppercase' }}>Avg Retrieval Score</span>
              <b style={{ fontSize: 28, margin: '8px 0 4px', color: 'var(--ink)' }}>
                {formatFixed(ragOverview.average_top_retrieval_score, 3)}
              </b>
              <small style={{ color: 'var(--muted)' }}>
                {formatCount(ragOverview.unique_documents_used)} docs used
              </small>
            </div>
          </div>
        </div>
      )}

      {/* Cloud & System Status Section */}
      <div className="settings-grid" style={{ marginTop: 24 }}>
        <section className="settings-card">
          <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 14 }}>
            <div style={{ width: 40, height: 40, borderRadius: 12, background: 'var(--tint)', display: 'grid', placeItems: 'center', color: 'var(--ink)' }}>
              <Icon name="database" size={20} />
            </div>
            <div>
              <h3 style={{ margin: 0, fontSize: 16 }}>Cloud Object Storage Foundation</h3>
              <p style={{ margin: 0, fontSize: 12, color: 'var(--muted)' }}>PostgreSQL Metadata + S3/Supabase Storage</p>
            </div>
          </div>
          <div style={{ fontSize: 13, color: 'var(--muted)', lineHeight: 1.6, borderTop: '1px solid var(--line)', paddingTop: 14 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', padding: '6px 0' }}>
              <span>Target Bucket:</span>
              <strong style={{ color: 'var(--text)' }}>ktu-documents</strong>
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', padding: '6px 0' }}>
              <span>Storage Provider:</span>
              <strong style={{ color: 'var(--success)', display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                <Icon name="check" size={14} />
                <span>Cloud Storage Ready</span>
              </strong>
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', padding: '6px 0' }}>
              <span>Allowed Upload Format:</span>
              <strong style={{ color: 'var(--text)' }}>PDF only (.pdf)</strong>
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', padding: '6px 0' }}>
              <span>Max Upload Limit:</span>
              <strong style={{ color: 'var(--text)' }}>25 MB per document</strong>
            </div>
          </div>
        </section>

        <section className="settings-card">
          <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 14 }}>
            <div style={{ width: 40, height: 40, borderRadius: 12, background: 'var(--tint)', display: 'grid', placeItems: 'center', color: 'var(--ink)' }}>
              <Icon name="graduation" size={20} />
            </div>
            <div>
              <h3 style={{ margin: 0, fontSize: 16 }}>Quick Administrative Actions</h3>
              <p style={{ margin: 0, fontSize: 12, color: 'var(--muted)' }}>Direct management shortcuts</p>
            </div>
          </div>
          <div style={{ display: 'grid', gap: 10, borderTop: '1px solid var(--line)', paddingTop: 14 }}>
            <Link to="/admin/subjects" className="setting-row" style={{ textDecoration: 'none' }}>
              <span>
                <Icon name="subjects" />
                <b>Subject Curriculum</b>
                <small>Add, update, or remove subjects for CSE S7 and future semesters.</small>
              </span>
              <Icon name="chevronRight" size={16} />
            </Link>
            <Link to="/admin/documents" className="setting-row" style={{ textDecoration: 'none' }}>
              <span>
                <Icon name="file" />
                <b>Academic Documents Quality</b>
                <small>Inspect document readiness, STAIR metadata, and reprocess safely.</small>
              </span>
              <Icon name="chevronRight" size={16} />
            </Link>
            <Link to="/admin/rag" className="setting-row" style={{ textDecoration: 'none' }}>
              <span>
                <Icon name="brain" />
                <b>RAG Observability & Evaluation</b>
                <small>Inspect retrieval scores, latency percentiles, failure queries, and run benchmarks.</small>
              </span>
              <Icon name="chevronRight" size={16} />
            </Link>
          </div>
        </section>
      </div>
    </Page>
  );
}
