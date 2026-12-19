import test from 'node:test';
import assert from 'node:assert/strict';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router-dom';
import { AppProvider } from '../store/AppContext';
import SubjectContext from '../components/SubjectContext';
import ExamNoNotesState from '../components/ExamNoNotesState';
import AiUnavailableNotice from '../components/AiUnavailableNotice';
import AskedBeforeBadge from '../components/adaptive/AskedBeforeBadge';
import AdaptiveStudy from '../pages/AdaptiveStudy';
import Assistant from '../pages/Assistant';
import { ApiHttpError } from '../services/api';
import { isModuleNotesUnavailableError } from '../utils/examPracticeErrors';
import {
  getMockMasterySummary,
  getMockAdaptivePlan,
  getMockAdaptiveConcepts,
  setMockScenario,
} from '../mocks/adaptiveFixtures';
import {
  getDevDemoChatData,
  getDevDemoPracticeData,
  getDevDemoSubjectDetail,
  getDevDemoLeaderboardData,
} from '../mocks/demoDashboard';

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

test('SubjectContext renders No subject chosen + Choose a subject when null, and Change when set', () => {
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
  assert.match(htmlEmpty, /Choose a subject/);

  const htmlActive = renderToStaticMarkup(
    <AppProvider>
      <SubjectContext subjects={subjects} value={subjects[0]} onChange={() => {}} />
    </AppProvider>
  );
  assert.match(htmlActive, /CST201 · Data Structures/);
  assert.match(htmlActive, /Change/);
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

test('ExamNoNotesState renders Module N heading and shows Use PYQs only when hasPyqs is true', () => {
  const withoutPyqs = renderToStaticMarkup(
    <ExamNoNotesState
      moduleLabel="Module 4"
      hasPyqs={false}
      onPickAnotherModule={() => {}}
      onUsePyqs={() => {}}
    />
  );
  assert.match(withoutPyqs, /No notes for Module 4 yet/);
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
  assert.match(withPyqs, /No notes for Module 4 yet/);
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

test('AdaptiveStudy with no activeSubject shows only the choose-a-subject prompt', () => {
  installMemoryStorage();
  const html = renderToStaticMarkup(
    <MemoryRouter>
      <AppProvider>
        <AdaptiveStudy />
      </AppProvider>
    </MemoryRouter>
  );
  assert.match(html, /No subject chosen/);
  assert.match(html, /Choose a subject to view your study plan/);
  assert.doesNotMatch(html, /PROJECTED EXAM SCORE/);
});

test('Assistant with no activeSubject hides starter chips and prompts to choose a subject', () => {
  installMemoryStorage();
  const html = renderToStaticMarkup(
    <MemoryRouter>
      <AppProvider>
        <Assistant />
      </AppProvider>
    </MemoryRouter>
  );
  assert.match(html, /No subject chosen/);
  assert.match(html, /Choose a subject above to start asking questions/);
  assert.doesNotMatch(html, /assistant-starter-chips/);
});

test('Adaptive empty scenario has 0 answers, 0 streak, and 0 XP', () => {
  setMockScenario('empty');
  const summary = getMockMasterySummary('demo-cst201');
  assert.equal(summary.student_events_count, 0);
  assert.equal(summary.streak.current_streak, 0);
  assert.equal(summary.mastery_xp_total, 0);
  assert.equal(summary.mastery_xp_today, 0);
  assert.equal(summary.projected_score, null);
  assert.equal(summary.reliability, 'insufficient_evidence');

  const plan = getMockAdaptivePlan('demo-cst201');
  assert.equal(plan.student_events_count, 0);
  const concepts = getMockAdaptiveConcepts('demo-cst201');
  assert.equal(concepts.student_events_count, 0);
  setMockScenario('ok');
});

test('Demo fixtures use S3 CST201 subjects and contain no S7 CST401 references', () => {
  const chat = getDevDemoChatData();
  const practice = getDevDemoPracticeData(null);
  const detail = getDevDemoSubjectDetail();
  const leaderboard = getDevDemoLeaderboardData();
  const blob = JSON.stringify({ chat, practice, detail, leaderboard });
  assert.doesNotMatch(blob, /CST401|MCN401|CET415|CSL411/);
  assert.equal(detail.subject.code, 'CST201');
  assert.equal(detail.subject.semester, 'S3');
  assert.equal(leaderboard.semester, 'S3');
});
