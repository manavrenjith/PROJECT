import { Icon } from './Icons';

export interface ExamNoNotesStateProps {
  moduleLabel?: string;
  message?: string;
  hasPyqs?: boolean;
  onPickAnotherModule: () => void;
  onUsePyqs?: () => void;
}

export default function ExamNoNotesState({
  moduleLabel,
  message,
  hasPyqs = false,
  onPickAnotherModule,
  onUsePyqs,
}: ExamNoNotesStateProps) {
  const copy =
    message ||
    (moduleLabel
      ? `No notes have been loaded for ${moduleLabel} of this subject yet.`
      : 'No notes have been loaded for this module yet.');

  return (
    <div className="ui-empty-state" role="status" data-testid="exam-no-notes-state">
      <div className="ui-empty-icon" aria-hidden="true">
        <Icon name="book" size={20} />
      </div>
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
