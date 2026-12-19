import { useState } from 'react';
import { useApp, type ActiveSubject } from '../store/AppContext';
import Chip from './Chip';

export interface SubjectContextProps {
  subjects: ActiveSubject[];
  value?: ActiveSubject | null;
  onChange?: (subject: ActiveSubject | null) => void;
  label?: string;
}

export default function SubjectContext({
  subjects,
  value,
  onChange,
  label = 'Active subject',
}: SubjectContextProps) {
  const { activeSubject, setActiveSubject } = useApp();
  const [editing, setEditing] = useState(false);

  const current = value !== undefined ? value : activeSubject;
  const commit = onChange ?? setActiveSubject;

  const handleSelectChange = (id: string) => {
    if (!id) {
      commit(null);
      setEditing(false);
      return;
    }
    const found = subjects.find((s) => s.id === id);
    if (found) {
      commit(found);
    }
    setEditing(false);
  };

  return (
    <div className="subject-context" data-testid="subject-context">
      <Chip data-testid="subject-context-chip">
        {current ? `${current.code} · ${current.name}` : 'No subject chosen'}
      </Chip>
      {subjects.length > 0 && (
        <button
          type="button"
          className="outline-btn subject-context-btn"
          aria-expanded={editing}
          onClick={() => setEditing((v) => !v)}
        >
          {editing ? 'Cancel' : current ? 'Change' : 'Choose a subject'}
        </button>
      )}
      {editing && subjects.length > 0 && (
        <select
          aria-label={label}
          className="subject-context-select"
          value={current?.id || ''}
          onChange={(e) => handleSelectChange(e.target.value)}
        >
          <option value="" disabled>
            Choose a subject
          </option>
          {subjects.map((s) => (
            <option key={s.id} value={s.id}>
              {s.code} — {s.name}
            </option>
          ))}
        </select>
      )}
    </div>
  );
}
