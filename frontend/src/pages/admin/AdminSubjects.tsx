import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../../services/api';
import { Icon } from '../../components/Icons';
import Page from '../../components/Page';
import type { AcademicSubject } from '../../types';

export default function AdminSubjects() {
  const navigate = useNavigate();
  const [subjects, setSubjects] = useState<AcademicSubject[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedSemester, setSelectedSemester] = useState('S7');
  const [search, setSearch] = useState('');
  const [error, setError] = useState<string | null>(null);

  // Modal states
  const [modalOpen, setModalOpen] = useState(false);
  const [editSubject, setEditSubject] = useState<AcademicSubject | null>(null);
  const [branch, setBranch] = useState('CSE');
  const [semester, setSemester] = useState('S7');
  const [code, setCode] = useState('');
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [saving, setSaving] = useState(false);
  const [modalError, setModalError] = useState<string | null>(null);

  const fetchSubjects = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.admin.getSubjects({
        branch: 'CSE',
        semester: selectedSemester === 'ALL' ? undefined : selectedSemester,
      });
      setSubjects(data.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to fetch subjects');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchSubjects();
  }, [selectedSemester]);

  const openAddModal = () => {
    setEditSubject(null);
    setBranch('CSE');
    setSemester(selectedSemester === 'ALL' ? 'S7' : selectedSemester);
    setCode('');
    setName('');
    setDescription('');
    setModalError(null);
    setModalOpen(true);
  };

  const openEditModal = (s: AcademicSubject) => {
    setEditSubject(s);
    setBranch(s.branch);
    setSemester(s.semester);
    setCode(s.code);
    setName(s.name);
    setDescription(s.description || '');
    setModalError(null);
    setModalOpen(true);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!code.trim() || !name.trim()) {
      setModalError('Subject code and name are required.');
      return;
    }
    setSaving(true);
    setModalError(null);
    try {
      if (editSubject) {
        await api.admin.updateSubject(editSubject.id, {
          branch: branch.trim().toUpperCase(),
          semester: semester.trim().toUpperCase(),
          code: code.trim().toUpperCase(),
          name: name.trim(),
          description: description.trim() || undefined,
        });
      } else {
        await api.admin.createSubject({
          branch: branch.trim().toUpperCase(),
          semester: semester.trim().toUpperCase(),
          code: code.trim().toUpperCase(),
          name: name.trim(),
          description: description.trim() || undefined,
        });
      }
      setModalOpen(false);
      await fetchSubjects();
    } catch (err) {
      setModalError(err instanceof Error ? err.message : 'Operation failed');
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (id: string, codeName: string) => {
    if (!window.confirm(`Are you sure you want to delete ${codeName}? Associated documents will also be removed.`)) {
      return;
    }
    try {
      await api.admin.deleteSubject(id);
      await fetchSubjects();
    } catch (err) {
      alert(err instanceof Error ? err.message : 'Failed to delete subject');
    }
  };

  const filteredSubjects = subjects.filter(
    (s) =>
      s.code.toLowerCase().includes(search.toLowerCase()) ||
      s.name.toLowerCase().includes(search.toLowerCase()) ||
      (s.description && s.description.toLowerCase().includes(search.toLowerCase()))
  );

  return (
    <Page wide>
      <div className="page-heading">
        <div>
          <span className="eyebrow">ADMINISTRATION</span>
          <h1>KTU Subjects</h1>
          <p>Configure course subjects, syllabus codes, and semesters.</p>
        </div>
        <div style={{ display: 'flex', gap: 10 }}>
          <button className="outline-btn" onClick={() => navigate('/admin')}>
            <Icon name="chevronLeft" size={16} />
            <span>Dashboard</span>
          </button>
          <button className="primary-btn" onClick={openAddModal}>
            <Icon name="plus" size={16} />
            <span>Add Subject</span>
          </button>
        </div>
      </div>

      {error && (
        <div style={{ padding: '12px 16px', background: 'var(--danger-subtle)', border: '1px solid var(--danger)', borderRadius: 12, color: 'var(--danger)', marginBottom: 20, fontSize: 13 }}>
          {error}
        </div>
      )}

      {/* Filter and Search Bar */}
      <div className="filterbar">
        <div className="admin-search-wrap">
          <Icon name="search" size={16} className="admin-search-icon" />
          <input
            type="text"
            aria-label="Search subjects by code or name"
            placeholder="Search by code or subject name..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="admin-search-input"
          />
        </div>
        <select value={selectedSemester} onChange={(e) => setSelectedSemester(e.target.value)}>
          <option value="S7">Semester S7</option>
          <option value="S8">Semester S8</option>
          <option value="S6">Semester S6</option>
          <option value="S5">Semester S5</option>
          <option value="S4">Semester S4</option>
          <option value="S3">Semester S3</option>
          <option value="S2">Semester S2</option>
          <option value="S1">Semester S1</option>
          <option value="ALL">All Semesters</option>
        </select>
      </div>

      {/* Subjects List */}
      {loading ? (
        <div style={{ padding: 40, textAlign: 'center', color: 'var(--muted)', fontSize: 14 }}>Loading subjects...</div>
      ) : filteredSubjects.length === 0 ? (
        <div style={{ padding: 50, textAlign: 'center', background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 18 }}>
          <p style={{ margin: '0 0 14px', color: 'var(--muted)', fontSize: 14 }}>No subjects found for semester {selectedSemester}.</p>
          <button className="primary-btn" onClick={openAddModal}>Add First Subject</button>
        </div>
      ) : (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(320px, 1fr))', gap: 16 }}>
          {filteredSubjects.map((s) => (
            <div
              key={s.id}
              className="settings-card"
              style={{ padding: 20, display: 'flex', flexDirection: 'column', justifyContent: 'space-between' }}
            >
              <div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
                  <span style={{ fontSize: 12, fontWeight: 700, letterSpacing: 0.5, color: 'var(--ink)', background: 'var(--tint)', border: '1px solid var(--line)', padding: '3px 8px', borderRadius: 6 }}>
                    {s.code}
                  </span>
                  <span style={{ fontSize: 11, color: 'var(--muted)', background: 'var(--panel3)', padding: '3px 8px', borderRadius: 6 }}>
                    {s.semester} {s.branch}
                  </span>
                </div>
                <h3 style={{ margin: '0 0 8px', fontSize: 16 }}>{s.name}</h3>
                {s.description?.trim() && (
                  <p style={{ margin: 0, fontSize: 12, color: 'var(--muted)', lineHeight: 1.5 }}>
                    {s.description}
                  </p>
                )}
              </div>

              <div style={{ borderTop: '1px solid var(--line)', marginTop: 18, paddingTop: 14, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: 12, color: 'var(--muted)' }}>
                  <b>{s.document_count}</b> {s.document_count === 1 ? 'document' : 'documents'}
                </span>
                <div style={{ display: 'flex', gap: 8 }}>
                  <button
                    className="outline-btn"
                    onClick={() => openEditModal(s)}
                    style={{ padding: '6px 12px', fontSize: 12 }}
                  >
                    Edit
                  </button>
                  <button
                    className="outline-btn"
                    onClick={() => handleDelete(s.id, `${s.code} - ${s.name}`)}
                    style={{ padding: '6px 12px', fontSize: 12, color: 'var(--danger)', borderColor: 'var(--danger)' }}
                  >
                    Delete
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Add / Edit Modal */}
      {modalOpen && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            zIndex: 999,
            display: 'grid',
            placeItems: 'center',
            background: 'var(--scrim)',
            backdropFilter: 'blur(16px)',
            padding: 20,
          }}
          onClick={() => setModalOpen(false)}
        >
          <div
            style={{
              width: '100%',
              maxWidth: 480,
              background: 'var(--panel2)',
              border: '1px solid var(--line)',
              borderRadius: 22,
              padding: 28,
              boxShadow: 'none',
            }}
            onClick={(e) => e.stopPropagation()}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 20 }}>
              <h2 style={{ margin: 0, fontSize: 20 }}>{editSubject ? 'Edit Subject' : 'Add New Subject'}</h2>
              <button
                onClick={() => setModalOpen(false)}
                style={{ background: 'transparent', color: 'var(--muted)', cursor: 'pointer', fontSize: 18 }}
              >
                <Icon name="close" size={18} />
              </button>
            </div>

            {modalError && (
              <div style={{ padding: '10px 14px', background: 'var(--danger-subtle)', border: '1px solid var(--danger)', borderRadius: 10, color: 'var(--danger)', marginBottom: 16, fontSize: 12 }}>
                {modalError}
              </div>
            )}

            <form onSubmit={handleSave} style={{ display: 'grid', gap: 14 }}>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
                <div>
                  <label style={{ display: 'block', fontSize: 11, color: 'var(--muted)', marginBottom: 6 }}>Branch</label>
                  <input
                    type="text"
                    value={branch}
                    onChange={(e) => setBranch(e.target.value)}
                    required
                    style={{ width: '100%', padding: '10px 12px', background: 'var(--panel3)', border: '1px solid var(--line)', borderRadius: 10, color: 'var(--text)', fontSize: 13 }}
                  />
                </div>
                <div>
                  <label style={{ display: 'block', fontSize: 11, color: 'var(--muted)', marginBottom: 6 }}>Semester</label>
                  <select
                    value={semester}
                    onChange={(e) => setSemester(e.target.value)}
                    style={{ width: '100%', padding: '10px 12px', background: 'var(--panel3)', border: '1px solid var(--line)', borderRadius: 10, color: 'var(--text)', fontSize: 13 }}
                  >
                    <option value="S1">S1</option>
                    <option value="S2">S2</option>
                    <option value="S3">S3</option>
                    <option value="S4">S4</option>
                    <option value="S5">S5</option>
                    <option value="S6">S6</option>
                    <option value="S7">S7</option>
                    <option value="S8">S8</option>
                  </select>
                </div>
              </div>

              <div>
                <label style={{ display: 'block', fontSize: 11, color: 'var(--muted)', marginBottom: 6 }}>KTU Course Code</label>
                <input
                  type="text"
                  placeholder="e.g. CS701 or CST401"
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                  required
                  style={{ width: '100%', padding: '10px 12px', background: 'var(--panel3)', border: '1px solid var(--line)', borderRadius: 10, color: 'var(--text)', fontSize: 13 }}
                />
              </div>

              <div>
                <label style={{ display: 'block', fontSize: 11, color: 'var(--muted)', marginBottom: 6 }}>Course Name</label>
                <input
                  type="text"
                  placeholder="e.g. Compiler Design"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  required
                  style={{ width: '100%', padding: '10px 12px', background: 'var(--panel3)', border: '1px solid var(--line)', borderRadius: 10, color: 'var(--text)', fontSize: 13 }}
                />
              </div>

              <div>
                <label style={{ display: 'block', fontSize: 11, color: 'var(--muted)', marginBottom: 6 }}>Description / Outline</label>
                <textarea
                  placeholder="Brief overview of course modules..."
                  rows={3}
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  style={{ width: '100%', padding: '10px 12px', background: 'var(--panel3)', border: '1px solid var(--line)', borderRadius: 10, color: 'var(--text)', fontSize: 13, resize: 'none' }}
                />
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, marginTop: 10 }}>
                <button
                  type="button"
                  className="outline-btn"
                  onClick={() => setModalOpen(false)}
                  disabled={saving}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="primary-btn"
                  disabled={saving}
                >
                  {saving ? 'Saving...' : editSubject ? 'Update Subject' : 'Create Subject'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </Page>
  );
}
