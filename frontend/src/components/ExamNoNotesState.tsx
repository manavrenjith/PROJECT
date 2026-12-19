import { Icon } from './Icons';

export interface ExamNoNotesStateProps {
  moduleLabel?: string;
  message?: string;
  hasPyqs?: boolean;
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
  message,
  hasPyqs = false,
  onPickAnotherModule,
  onUsePyqs,
}: ExamNoNotesStateProps) {
  const headingModule = normalizeModuleHeading(moduleLabel);
  const heading = `No notes for ${headingModule} yet`;
  const copy =
    message ||
    (moduleLabel
      ? `No notes have been loaded for ${headingModule} of this subject yet.`
      : 'No notes have been loaded for this module yet.');

  return (
    <div className="ui-empty-state" role="status" data-testid="exam-no-notes-state">
      <div className="ui-empty-icon" aria-hidden="true">
        <Icon name="book" size={20} />
      </div>
      <h3 style={{ margin: '0 0 6px', fontSize: 16 }}>{heading}</h3>
      <p className="ui-empty-message">{copy}</p>
      <div className="ui-empty-actions">
        <button type="button" className="primary-btn" onClick={onPickAnotherModule}>
          Pick another module
        </button>
        {hasPyqs && onUsePyqs && (
          <button type="button" className="outline-btn" onClick={onUsePyqs}>
            Use PYQs
          </button>
        )}
      </div>
    </div>
  );
}
