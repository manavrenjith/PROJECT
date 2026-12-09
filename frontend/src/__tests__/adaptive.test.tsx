import test from 'node:test';
import assert from 'node:assert/strict';
import { renderToStaticMarkup } from 'react-dom/server';
import { ApiHttpError } from '../services/api';
import {
  probeAdaptiveFeatures,
  resetAdaptiveFeatureCache,
} from '../services/adaptiveFeatures';
import { readStoredExamDate, writeStoredExamDate } from '../utils/examDateStorage';
import { buildPracticeSearchParams } from '../utils/practiceLink';
import {
  EXAM_PRACTICE_QUALITY_ERROR_MESSAGE,
  formatExamPracticeGenerateError,
} from '../utils/examPracticeErrors';
import ExamPracticeTargetingNotice from '../components/adaptive/ExamPracticeTargetingNotice';
import QuestionSourceBadge from '../components/adaptive/QuestionSourceBadge';
import MasteryDashboardPanel from '../components/adaptive/MasteryDashboardPanel';
import TodaysPlanPanel from '../components/adaptive/TodaysPlanPanel';
import QuestionTutorControls, {
  canRequestNextHint,
  getDefaultMaxHintLevel,
} from '../components/adaptive/QuestionTutorControls';
import type { AdaptivePlanV2Response, MasterySummaryResponse } from '../types';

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
    key(idx: number) {
      return Array.from(store.keys())[idx] ?? null;
    },
    get length() {
      return store.size;
    },
  };
  Object.defineProperty(globalThis, 'window', {
    value: globalThis,
    configurable: true,
    writable: true,
  });
  Object.defineProperty(globalThis, 'localStorage', {
    value: mockStorage,
    configurable: true,
    writable: true,
  });
}

function makeBaseSummary(overrides: Partial<MasterySummaryResponse> = {}): MasterySummaryResponse {
  return {
    subject_id: 'subj-1',
    exam_date: '2026-12-27',
    assumed_exam_date: true,
    projected_score: 68.4,
    available_marks: 100,
    projected_share: 0.684,
    uncertainty_note: 'Approximate estimate only.',
    reliability: 'ok',
    weights_confidence: 'reviewed',
    student_events_count: 28,
    min_events_required: 20,
    per_module: [],
    streak: {
      current_streak: 3,
      freezes_available: 1,
      freezes_earned: 1,
      freezes_used: 0,
      total_review_days: 9,
    },
    mastered_concepts_count: 2,
    mastery_xp_today: 24,
    daily_xp_cap: 100,
    mastery_xp_total: 180,
    recent_badges: [],
    calibration: null,
    rated_answers_count: 4,
    calibration_min_rated: 20,
    ...overrides,
  };
}

test('feature probe reads /adaptive/features and caches result; falls back cleanly on 404 for older backend', async () => {
  installMemoryStorage({ ktu_ai_auth_token: 'test-token' });
  resetAdaptiveFeatureCache();

  let featuresCalls = 0;
  let readFallbackCalls = 0;

  const caps = await probeAdaptiveFeatures(undefined, {
    features: async () => {
      featuresCalls += 1;
      return {
        adaptive_plan: true,
        mastery_gamification: false,
        hint_tutor: true,
        concept_targeted_practice: true,
      };
    },
    readFallback: {
      mastery: async () => {
        readFallbackCalls += 1;
        return {};
      },
      plan: async () => ({}),
      concepts: async () => ({}),
    },
  });

  assert.equal(caps.probedReadEndpoints, true);
  assert.equal(caps.probedHint, true);
  assert.equal(caps.plan, true);
  assert.equal(caps.concepts, true);
  assert.equal(caps.mastery, false);
  assert.equal(caps.hint, true);
  assert.equal(caps.conceptTargetedPractice, true);
  assert.equal(readFallbackCalls, 0);

  // Subsequent probe hits session cache
  const cached = await probeAdaptiveFeatures(undefined, {
    features: async () => {
      featuresCalls += 1;
      return {
        adaptive_plan: false,
        mastery_gamification: false,
        hint_tutor: false,
        concept_targeted_practice: false,
      };
    },
  });
  assert.equal(featuresCalls, 1);
  assert.equal(cached.conceptTargetedPractice, true);

  // Older backend returning 404 on /adaptive/features falls back to 3 read probes without error
  resetAdaptiveFeatureCache();
  const fallbackCaps = await probeAdaptiveFeatures('subj-1', {
    features: async () => {
      throw new ApiHttpError(404, 'Not found');
    },
    readFallback: {
      mastery: async () => {
        throw new ApiHttpError(404, 'Not enabled');
      },
      plan: async () => ({ ok: true }),
      concepts: async () => {
        throw new ApiHttpError(404, 'Not found');
      },
    },
  });

  assert.equal(fallbackCaps.probedReadEndpoints, true);
  assert.equal(fallbackCaps.probedHint, true);
  assert.equal(fallbackCaps.mastery, false);
  assert.equal(fallbackCaps.plan, true);
  assert.equal(fallbackCaps.concepts, false);
  assert.equal(fallbackCaps.hint, false);
  assert.equal(fallbackCaps.conceptTargetedPractice, false);
});

test('concept-targeted practice link and notice render practising concept or quiet module fallback', () => {
  const targetedQs = buildPracticeSearchParams({
    subjectId: 'subj-1',
    moduleLabel: 'Module 2',
    topicLabel: 'Alpha Beta Pruning',
    conceptId: 'concept-123',
    conceptTargetedEnabled: true,
  });
  assert.match(targetedQs, /conceptId=concept-123/);
  assert.match(targetedQs, /mode=MODULE_PRACTICE/);

  const moduleOnlyQs = buildPracticeSearchParams({
    subjectId: 'subj-1',
    moduleLabel: 'Module 2',
    topicLabel: 'Alpha Beta Pruning',
    conceptId: 'concept-123',
    conceptTargetedEnabled: false,
  });
  assert.doesNotMatch(moduleOnlyQs, /conceptId=/);

  const practisingHtml = renderToStaticMarkup(
    <ExamPracticeTargetingNotice
      conceptName="Alpha Beta Pruning"
      conceptTargeting="targeted"
      isConceptTargetedEnabled={true}
      hasConceptId={true}
    />
  );
  assert.match(practisingHtml, /Practising: Alpha Beta Pruning/);
  assert.doesNotMatch(practisingHtml, /Not enough notes found/);

  const fallbackHtml = renderToStaticMarkup(
    <ExamPracticeTargetingNotice
      conceptName="Alpha Beta Pruning"
      conceptTargeting="fallback_module"
      isConceptTargetedEnabled={true}
      hasConceptId={true}
    />
  );
  assert.match(fallbackHtml, /Not enough notes found for this concept, practising the module instead/);
  assert.doesNotMatch(fallbackHtml, /Practising:/);
});

test('MasteryDashboardPanel renders progress bar and hides projected score when insufficient_evidence', () => {
  const summary = makeBaseSummary({
    projected_score: 77.7,
    projected_share: null,
    reliability: 'insufficient_evidence',
    student_events_count: 7,
    min_events_required: 20,
  });

  const html = renderToStaticMarkup(
    <MasteryDashboardPanel
      summary={summary}
      loading={false}
      error={null}
      storedExamDate={null}
      storageWarning={null}
      onExamDateChange={() => {}}
    />
  );

  assert.match(html, /data-testid="insufficient-evidence-progress"/);
  assert.match(html, /13 more answers to unlock your projected score/);
  assert.match(html, /7 \/ 20 answers/);
  assert.doesNotMatch(html, /data-testid="projected-score-value"/);
  assert.doesNotMatch(html, /about 78/);
});

test('examDateStorage handles localStorage failures gracefully and MasteryDashboardPanel renders storage warning', () => {
  Object.defineProperty(globalThis, 'window', {
    value: globalThis,
    configurable: true,
    writable: true,
  });
  Object.defineProperty(globalThis, 'localStorage', {
    value: {
      getItem() {
        throw new Error('SecurityError: storage disabled');
      },
      setItem() {
        throw new Error('QuotaExceededError: storage blocked');
      },
      removeItem() {
        throw new Error('SecurityError');
      },
    },
    configurable: true,
    writable: true,
  });

  const readRes = readStoredExamDate('subj-1');
  assert.equal(readRes.date, null);
  assert.equal(readRes.storageOk, false);

  const writeRes = writeStoredExamDate('subj-1', '2026-12-20');
  assert.equal(writeRes.storageOk, false);
  assert.ok(writeRes.error && writeRes.error.length > 0);

  const html = renderToStaticMarkup(
    <MasteryDashboardPanel
      summary={makeBaseSummary()}
      loading={false}
      error={null}
      storedExamDate={null}
      storageWarning={writeRes.error ?? null}
      onExamDateChange={() => {}}
    />
  );

  assert.match(html, /role="status"/);
  assert.match(html, /QuotaExceededError: storage blocked/);
});

test('TodaysPlanPanel renders calm notice and omits scheduler marks in fallback mode', () => {
  const fallbackPlan: AdaptivePlanV2Response = {
    subject_id: 'subj-1',
    minutes_budget: 45,
    minutes_used: 30,
    total_expected_marks_gained: 4.5,
    assumed_exam_date: true,
    weights_confidence: 'none',
    weights_papers_count: 0,
    weights_tagged_items_count: 0,
    student_events_count: 5,
    reliability: 'insufficient_evidence',
    fallback_used: true,
    arm: 'fallback',
    policy_name: 'legacy_v1',
    parameters_version: 'v1',
    reason: 'Fewer than 20 logged answers.',
    items: [
      {
        concept_key: 'astar',
        display_name: 'A* Search',
        module: 'Module 1',
        activity_name: 'guided_practice',
        minutes: 15,
        expected_marks_gained: 1.5,
        weight: 0,
        evidence_count: 1,
        weight_papers_count: 0,
        weight_items_count: 0,
        reason: 'Recommended from recent weak topics.',
      },
    ],
  };

  const html = renderToStaticMarkup(
    <TodaysPlanPanel
      plan={fallbackPlan}
      loading={false}
      error={null}
      minutesBudget={45}
      onMinutesChange={() => {}}
      onStartItem={() => {}}
    />
  );

  assert.match(html, /data-testid="plan-fallback-banner"/);
  assert.match(html, /Using the standard recommendations until you have more history/);
  assert.doesNotMatch(html, /adaptive-gain-badge/);
  assert.doesNotMatch(html, /\+4\.50|\+1\.50/);
});

test('QuestionTutorControls enforces per-source hint level caps', () => {
  assert.equal(getDefaultMaxHintLevel('quiz'), 4);
  assert.equal(getDefaultMaxHintLevel('exam_practice'), 4);
  assert.equal(getDefaultMaxHintLevel('daily_task'), 3);

  assert.equal(canRequestNextHint(2, 3), true);
  assert.equal(canRequestNextHint(3, 3), false);

  const htmlAtCap = renderToStaticMarkup(
    <QuestionTutorControls
      questionId="q-1"
      source="daily_task"
      showHintButton={true}
      showConfidenceInput={true}
      confidence={4}
      onConfidenceChange={() => {}}
      maxHintLevelUsed={3}
      onMaxHintLevelChange={() => {}}
    />
  );

  assert.match(htmlAtCap, /disabled=""/);
  assert.match(htmlAtCap, /Max hint level reached \(3\/3\)/);
  assert.match(htmlAtCap, /Hints used: Level 3/);

  const htmlActive = renderToStaticMarkup(
    <QuestionTutorControls
      questionId="q-2"
      source="quiz"
      showHintButton={true}
      showConfidenceInput={true}
      confidence={undefined}
      onConfidenceChange={() => {}}
      maxHintLevelUsed={1}
      onMaxHintLevelChange={() => {}}
    />
  );

  assert.match(htmlActive, /Hint \(Level 2 of 4\)/);
  assert.match(htmlActive, /Hints used: Level 1/);
});

test('QuestionSourceBadge renders neutral Reviewed question marker only for bank-served items', () => {
  const bankHtml = renderToStaticMarkup(
    <QuestionSourceBadge questionSource="bank" sessionSource="mixed" />
  );
  assert.match(bankHtml, /data-testid="reviewed-question-badge"/);
  assert.match(bankHtml, /Reviewed question/);

  const sessionBankFallbackHtml = renderToStaticMarkup(
    <QuestionSourceBadge questionSource={undefined} sessionSource="bank" />
  );
  assert.match(sessionBankFallbackHtml, /Reviewed question/);

  const generatedHtml = renderToStaticMarkup(
    <QuestionSourceBadge questionSource="generated" sessionSource="mixed" />
  );
  assert.equal(generatedHtml, '');

  const flagOffHtml = renderToStaticMarkup(
    <QuestionSourceBadge questionSource={undefined} sessionSource={undefined} />
  );
  assert.equal(flagOffHtml, '');
});

test('formatExamPracticeGenerateError maps 422 and 502 to friendly retry message', () => {
  const err422 = new ApiHttpError(
    422,
    'Generated questions could not satisfy KTU academic quality standards for this topic.'
  );
  const err502 = new ApiHttpError(
    502,
    'Generated questions could not satisfy KTU academic quality standards for this topic.'
  );
  const err400 = new ApiHttpError(
    400,
    'Insufficient KTU academic material is available for this practice session.'
  );

  assert.equal(formatExamPracticeGenerateError(err422), EXAM_PRACTICE_QUALITY_ERROR_MESSAGE);
  assert.equal(formatExamPracticeGenerateError(err502), EXAM_PRACTICE_QUALITY_ERROR_MESSAGE);
  assert.equal(
    formatExamPracticeGenerateError(err400),
    'Insufficient KTU academic material is available for this practice session.'
  );
  assert.equal(
    formatExamPracticeGenerateError(null),
    'Failed to generate exam practice session.'
  );
});
