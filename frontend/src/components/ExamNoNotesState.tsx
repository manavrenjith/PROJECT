import { Icon } from './Icons';

export interface ExamNoNotesStateProps {
  moduleLabel?: string;
  hasPyqs?: boolean;
  pyqCount?: number;
  onPickAnotherModule: () => void;
  onUsePyqs?: () => void;
}

function normalizeModuleHeading(moduleLabel?: string): string {
  if (!moduleLabel || !moduleLabel.trim()) return 'this module';
  const trimmed = moduleLabel.trim();
  const match = trimmed.match(/module\s*(\d+)/i);
  if (match) return `Module ${match[1]}`;
  if (/^\d+$/.test(trimmed)) return `Module ${trimmed}`;
  return trimmed;
}

export default function ExamNoNotesState({
  moduleLabel,
  hasPyqs = false,
  pyqCount = 0,
  onPickAnotherModule,
  onUsePyqs,
}: ExamNoNotesStateProps) {
  const headingModule = normalizeModuleHeading(moduleLabel);
  const heading = `No notes for ${headingModule} yet`;
  const effectivePaperCount = pyqCount > 0 ? pyqCount : 0;
  const showPyqBtn = Boolean(hasPyqs && effectivePaperCount > 0 && onUsePyqs);

  return (
    <div
      className="ui-empty-state"
      role="status"
      data-testid="exam-no-notes-state"
      style={{ alignItems: 'flex-start', textAlign: 'left', marginBottom: 20 }}
    >
      <div className="ui-empty-icon" aria-hidden="true">
        <Icon name="book" size={20} />
      </div>
      <h3 style={{ margin: '0 0 6px', fontSize: 16 }}>{heading}</h3>
      <p className="ui-empty-message" style={{ margin: '0 0 14px' }}>
        Pick a module that has notes, or practise from past papers.
      </p>
      <div className="ui-empty-actions" style={{ justifyContent: 'flex-start' }}>
        <button type="button" className="primary-btn" onClick={onPickAnotherModule}>
          Pick another module
        </button>
        {showPyqBtn && (
          <button type="button" className="outline-btn" onClick={onUsePyqs}>
            Use PYQs ({effectivePaperCount} {effectivePaperCount === 1 ? 'paper' : 'papers'})
          </button>
        )}
      </div>
    </div>
  );
}
