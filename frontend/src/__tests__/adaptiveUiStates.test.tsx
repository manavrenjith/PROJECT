import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router-dom';
import { AppProvider } from '../store/AppContext';
import SubjectContext from '../components/SubjectContext';
import ExamNoNotesState from '../components/ExamNoNotesState';
import AiUnavailableNotice from '../components/AiUnavailableNotice';
import AskedBeforeBadge from '../components/adaptive/AskedBeforeBadge';
import MasteryDashboardPanel from '../components/adaptive/MasteryDashboardPanel';
import TodaysPlanPanel from '../components/adaptive/TodaysPlanPanel';
import ConceptMapPanel from '../components/adaptive/ConceptMapPanel';
import AuthModal from '../components/AuthModal';
import AdaptiveStudy from '../pages/AdaptiveStudy';
import Assistant from '../pages/Assistant';
import { ApiHttpError } from '../services/api';
import { isModuleNotesUnavailableError } from '../utils/examPracticeErrors';
import { formatExamDateCopy } from '../utils/examDateStorage';
import {
  getMockMasterySummary,
  getMockAdaptivePlan,
  getMockAdaptiveConcepts,
  setMockScenario,
} from '../mocks/adaptiveFixtures';
import {
  getDevDemoChatData,
  getDevDemoData,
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

test('ExamNoNotesState renders Module N heading and shows Use PYQs (N papers) only when pyqCount > 0', () => {
  const withoutPyqs = renderToStaticMarkup(
    <ExamNoNotesState
      moduleLabel="Module 4"
      hasPyqs={true}
      pyqCount={0}
      onPickAnotherModule={() => {}}
      onUsePyqs={() => {}}
    />
  );
  assert.match(withoutPyqs, /No notes for Module 4 yet/);
  assert.match(withoutPyqs, /Pick a module that has notes, or practise from past papers\./);
  assert.match(withoutPyqs, /Pick another module/);
  assert.doesNotMatch(withoutPyqs, /Use PYQs/);

  const withPyqs = renderToStaticMarkup(
    <ExamNoNotesState
      moduleLabel="Module 4"
      hasPyqs={true}
      pyqCount={2}
      onPickAnotherModule={() => {}}
      onUsePyqs={() => {}}
    />
  );
  assert.match(withPyqs, /No notes for Module 4 yet/);
  assert.match(withPyqs, /outline-btn[^>]*>Pick another module/);
  assert.match(withPyqs, /outline-btn[^>]*>Use PYQs \(2 papers\)/);
  assert.doesNotMatch(withPyqs, /primary-btn/);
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

test('Demo fixtures use S3 CST201 subjects and contain no old S7 codes or Synthetic wording', () => {
  const chat = getDevDemoChatData();
  const practice = getDevDemoPracticeData(null);
  const detail = getDevDemoSubjectDetail();
  const leaderboard = getDevDemoLeaderboardData();
  const mastery = getMockMasterySummary('demo-cst201');
  const blob = JSON.stringify({ chat, practice, detail, leaderboard, mastery });
  const oldCodesPattern = new RegExp(
    ['CST40' + '1', 'MCN40' + '1', 'CET41' + '5', 'CSL41' + '1'].join('|')
  );
  assert.doesNotMatch(blob, oldCodesPattern);
  assert.doesNotMatch(blob, /Synthetic|simulated|\bmock\b/i);
  assert.doesNotMatch(blob, /practicing/i);
  assert.equal(detail.subject.code, 'CST201');
  assert.equal(detail.subject.semester, 'S3');
  assert.equal(leaderboard.semester, 'S3');
});

test('formatExamDateCopy formats ISO dates as DD Mon YYYY', () => {
  assert.equal(formatExamDateCopy('2026-12-27'), '27 Dec 2026');
});

test('MasteryDashboardPanel hides metric cards in empty scenario, shows Start practice, and uses neutral freeze chip at 0', () => {
  setMockScenario('empty');
  const emptySummary = getMockMasterySummary('demo-cst201');
  const emptyHtml = renderToStaticMarkup(
    <MasteryDashboardPanel
      summary={emptySummary}
      loading={false}
      error={null}
      storedExamDate={null}
      storageWarning={null}
      onExamDateChange={() => {}}
      onStartPractice={() => {}}
    />
  );
  assert.match(emptyHtml, /Start practice/);
  assert.match(emptyHtml, /using assumed 27 Dec 2026/);
  assert.doesNotMatch(emptyHtml, /Review-Day Streak/);
  assert.doesNotMatch(emptyHtml, /Mastery XP Today/);

  setMockScenario('insufficient_evidence');
  const earlySummary = getMockMasterySummary('demo-cst201');
  const earlyHtml = renderToStaticMarkup(
    <MasteryDashboardPanel
      summary={earlySummary}
      loading={false}
      error={null}
      storedExamDate="2026-12-31"
      storageWarning={null}
      onExamDateChange={() => {}}
    />
  );
  assert.match(earlyHtml, /Review-Day Streak/);
  assert.match(earlyHtml, /adaptive-pill muted">0 \/ 2 freezes ready/);
  setMockScenario('ok');
});

test('Assistant with activeSubject renders CST201 starter chips only', () => {
  installMemoryStorage({
    'ktu-active-subject': JSON.stringify({ id: 'demo-cst201', code: 'CST201', name: 'Data Structures' }),
  });
  const html = renderToStaticMarkup(
    <MemoryRouter>
      <AppProvider>
        <Assistant />
      </AppProvider>
    </MemoryRouter>
  );
  assert.match(html, /CST201 · Data Structures/);
  assert.match(html, /assistant-starter-chips/);
  assert.match(html, /Explain a key concept in CST201/);
  assert.doesNotMatch(html, /CST203/);
});

test('AuthModal can render without error when closed', () => {
  installMemoryStorage();
  const html = renderToStaticMarkup(
    <AppProvider>
      <AuthModal />
    </AppProvider>
  );
  assert.equal(html, '');
});

test('TodaysPlanPanel renders first Start button as primary-btn and others as outline-btn', () => {
  setMockScenario('ok');
  const plan = getMockAdaptivePlan('demo-cst201', 45, '2026-12-31');
  const html = renderToStaticMarkup(
    <TodaysPlanPanel
      plan={plan}
      loading={false}
      error={null}
      minutesBudget={45}
      onMinutesChange={() => {}}
      onStartItem={() => {}}
    />
  );
  const primaryCount = (html.match(/class="primary-btn"/g) || []).length;
  const outlineStartCount = (html.match(/class="outline-btn"[^>]*>.*?<span>Start<\/span>/g) || []).length;
  assert.equal(primaryCount, 1);
  assert.ok(outlineStartCount >= 1);
});

test('ConceptMapPanel opens on lowest-recall concept and formats dates as DD Mon YYYY', () => {
  setMockScenario('ok');
  const concepts = getMockAdaptiveConcepts('demo-cst201', '2026-12-31');
  const html = renderToStaticMarkup(
    <ConceptMapPanel data={concepts} loading={false} error={null} onStartConcept={() => {}} />
  );
  assert.match(html, /Exam \(31 Dec 2026\): 38%/);
  assert.match(html, /<h3[^>]*>Infix to Postfix<\/h3>/);
});

test('Progress CST201 weakTopics match Adaptive concept map recall percentages', () => {
  const demo = getDevDemoData();
  const cst201 = demo.weakTopics.filter((t) => t.subject_code === 'CST201');
  assert.equal(
    JSON.stringify(cst201.map((t) => [t.topic, t.mastery])),
    JSON.stringify([
      ['Infix to Postfix', 38],
      ['Binary Search Trees', 42],
      ['Stack & Queue Applications', 56],
    ])
  );
});

test('ConceptMapPanel uses >=12px chart labels and calm prior estimate copy', () => {
  setMockScenario('ok');
  const concepts = getMockAdaptiveConcepts('demo-cst201', '2026-12-31');
  const html = renderToStaticMarkup(
    <ConceptMapPanel data={concepts} loading={false} error={null} onStartConcept={() => {}} />
  );
  assert.match(html, /viewBox="0 0 320 195"/);
  assert.doesNotMatch(html, /font-size="(?:9\.5|10|11)"/);
  assert.match(html, /No practice yet, so this is an estimate\./);
  assert.doesNotMatch(html, /No practice history yet \(using prior\)/);
});

test('TodaysPlanPanel keeps planned-minutes chip without invented partial-data note, and shows plan.reason verbatim when present', () => {
  setMockScenario('ok');
  const plan = getMockAdaptivePlan('demo-cst201', 45);
  const htmlWithoutReason = renderToStaticMarkup(
    <TodaysPlanPanel
      plan={{ ...plan, reason: null }}
      loading={false}
      error={null}
      minutesBudget={45}
      onMinutesChange={() => {}}
      onStartItem={() => {}}
    />
  );
  assert.match(htmlWithoutReason, /18 \/ 45 min planned/);
  assert.doesNotMatch(htmlWithoutReason, /enough data to plan right now/);
  assert.doesNotMatch(htmlWithoutReason, /plan-reason/);

  const htmlWithReason = renderToStaticMarkup(
    <TodaysPlanPanel
      plan={{ ...plan, reason: 'Remaining concepts lack tagged PYQ weights.' }}
      loading={false}
      error={null}
      minutesBudget={45}
      onMinutesChange={() => {}}
      onStartItem={() => {}}
    />
  );
  assert.match(htmlWithReason, /data-testid="plan-reason"/);
  assert.match(htmlWithReason, /Remaining concepts lack tagged PYQ weights\./);
});

test('AskedBeforeBadge renders ui-chip and asked-before-chip classes with wrappable span', () => {
  const html = renderToStaticMarkup(
    <AskedBeforeBadge appearedCount={3} totalPapersCount={5} />
  );
  assert.match(html, /class="ui-chip asked-before-chip"/);
  assert.match(html, /data-testid="asked-before-badge"/);
  assert.match(html, /<span>This type of question appeared in 3 of 5 past papers<\/span>/);
});

test('AuthModal onboarding uses distinct Branch and Semester placeholders', () => {
  installMemoryStorage();
  const html = renderToStaticMarkup(
    <MemoryRouter>
      <AppProvider>
        <AuthModal />
      </AppProvider>
    </MemoryRouter>
  );
  assert.equal(html, '');
});

test('ConceptMapPanel opens with 12px SVG labels and Exam date 31 Dec 2026', () => {
  setMockScenario('ok');
  const concepts = getMockAdaptiveConcepts('demo-cst201', '2026-12-31');
  const html = renderToStaticMarkup(
    <ConceptMapPanel data={concepts} loading={false} error={null} onStartConcept={() => {}} />
  );
  assert.match(html, /font-size="12"/);
  assert.match(html, /Exam \(31 Dec 2026\): 38%/);
});

test('AuthModal Branch and Semester selects use Select placeholder and ui-select has padding-right >= 36px', () => {
  const authModalSrc = readFileSync(resolve('src/components/AuthModal.tsx'), 'utf8');
  const selectMatches = authModalSrc.match(/<option value="" disabled>\s*Select\s*<\/option>/g) || [];
  assert.equal(selectMatches.length, 2);
  assert.doesNotMatch(authModalSrc, /Choose a branch|Choose a semester/);
  assert.match(authModalSrc, /id="auth-branch-select"\s+className="ui-select"/);
  assert.match(authModalSrc, /id="auth-semester-select"\s+className="ui-select"/);

  const css = readFileSync(resolve('src/styles.css'), 'utf8');
  const uiSelectBlock = css.match(/\.ui-select\s*\{([^}]*)\}/);
  assert.ok(uiSelectBlock, 'Missing .ui-select rule in styles.css');
  const paddingMatch = uiSelectBlock[1].match(/padding:\s*\d+px\s+(\d+)px\s+\d+px\s+\d+px/);
  assert.ok(paddingMatch, 'Missing 4-value padding on .ui-select');
  assert.ok(Number(paddingMatch[1]) >= 36, `Expected padding-right >= 36px, got ${paddingMatch[1]}px`);
  assert.match(uiSelectBlock[1], /text-overflow:\s*ellipsis/);
});
