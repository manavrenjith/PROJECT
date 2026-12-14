import test from 'node:test';
import assert from 'node:assert/strict';
import { renderToStaticMarkup } from 'react-dom/server';
import { AppProvider } from '../store/AppContext';
import SubjectContext from '../components/SubjectContext';
import ExamNoNotesState from '../components/ExamNoNotesState';
import AiUnavailableNotice from '../components/AiUnavailableNotice';
import AskedBeforeBadge from '../components/adaptive/AskedBeforeBadge';
import { ApiHttpError } from '../services/api';
import { isModuleNotesUnavailableError } from '../utils/examPracticeErrors';

function installMemoryStorage(initial: Record<string, string> = {}) {
  const store = new Map<string, string>(Object.entries(initial));
  const mockStorage = {
    getItem(key: string) {
      return store.has(key) ? store.get(key)! : null;
    },
    setItem(key: string, value: string) {
      store.set(key, String(value));
    },
    removeItem(key: string) {
      store.delete(key);
    },
    clear() {
      store.clear();
    },
    key(index: number) {
      return Array.from(store.keys())[index] ?? null;
    },
    get length() {
      return store.size;
    },
  };
  (globalThis as unknown as { localStorage: Storage }).localStorage = mockStorage as Storage;
  return store;
}

test('SubjectContext renders No subject chosen when value is null and subject label when set', () => {
  installMemoryStorage();
  const subjects = [
    { id: 'sub-1', code: 'CST201', name: 'Data Structures' },
    { id: 'sub-2', code: 'CST203', name: 'Logic System Design' },
  ];

  const htmlEmpty = renderToStaticMarkup(
    <AppProvider>
      <SubjectContext subjects={subjects} value={null} onChange={() => {}} />
    </AppProvider>
  );
  assert.match(htmlEmpty, /No subject chosen/);
  assert.match(htmlEmpty, /Change/);

  const htmlActive = renderToStaticMarkup(
    <AppProvider>
      <SubjectContext subjects={subjects} value={subjects[0]} onChange={() => {}} />
    </AppProvider>
  );
  assert.match(htmlActive, /CST201 · Data Structures/);
});

test('isModuleNotesUnavailableError extracts structured 422 MODULE_NOTES_UNAVAILABLE detail', () => {
  const err = new ApiHttpError(422, 'raw', {
    code: 'MODULE_NOTES_UNAVAILABLE',
    message: 'No notes have been loaded for Module 4 of this subject yet.',
    subject_code: 'CST201',
    module: 'Module 4',
  });
  const parsed = isModuleNotesUnavailableError(err);
  assert.ok(parsed);
  assert.equal(parsed.module, 'Module 4');
  assert.equal(parsed.subjectCode, 'CST201');
  assert.equal(isModuleNotesUnavailableError(new ApiHttpError(502, 'bad gateway')), null);
});

test('ExamNoNotesState shows Use PYQs only when hasPyqs is true', () => {
  const withoutPyqs = renderToStaticMarkup(
    <ExamNoNotesState
      moduleLabel="Module 4"
      hasPyqs={false}
      onPickAnotherModule={() => {}}
      onUsePyqs={() => {}}
    />
  );
  assert.match(withoutPyqs, /Pick another module/);
  assert.doesNotMatch(withoutPyqs, /Use PYQs/);

  const withPyqs = renderToStaticMarkup(
    <ExamNoNotesState
      moduleLabel="Module 4"
      hasPyqs={true}
      onPickAnotherModule={() => {}}
      onUsePyqs={() => {}}
    />
  );
  assert.match(withPyqs, /Pick another module/);
  assert.match(withPyqs, /Use PYQs/);
});

test('AiUnavailableNotice renders alert message and Try again button', () => {
  const html = renderToStaticMarkup(
    <AiUnavailableNotice message="AI unavailable" onTryAgain={() => {}} />
  );
  assert.match(html, /AI unavailable/);
  assert.match(html, /Try again/);
});

test('AskedBeforeBadge renders only when both counts are valid', () => {
  assert.equal(renderToStaticMarkup(<AskedBeforeBadge />), '');
  assert.equal(renderToStaticMarkup(<AskedBeforeBadge appearedCount={3} />), '');
  assert.equal(renderToStaticMarkup(<AskedBeforeBadge appearedCount={3} totalPapersCount={0} />), '');

  const html = renderToStaticMarkup(<AskedBeforeBadge appearedCount={3} totalPapersCount={5} />);
  assert.match(html, /This type of question appeared in 3 of 5 past papers/);
});
