import { api, ApiHttpError, IS_MOCK_API } from './api';
import { authStorage } from './auth';

export type AdaptiveFeatureFlags = {
  mastery: boolean;
  plan: boolean;
  concepts: boolean;
  hint: boolean;
  probedReadEndpoints: boolean;
  probedHint: boolean;
};

const DEFAULT_FLAGS: AdaptiveFeatureFlags = {
  mastery: false,
  plan: false,
  concepts: false,
  hint: false,
  probedReadEndpoints: false,
  probedHint: false,
};

let sessionCache: AdaptiveFeatureFlags = { ...DEFAULT_FLAGS };
let inFlightReadProbe: Promise<AdaptiveFeatureFlags> | null = null;
let inFlightHintProbe: Promise<boolean> | null = null;
const listeners = new Set<() => void>();

function notifyListeners() {
  for (const fn of listeners) {
    fn();
  }
}

export function subscribeAdaptiveFeatures(fn: () => void): () => void {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}

export function getCachedAdaptiveFeatures(): AdaptiveFeatureFlags {
  return sessionCache;
}

export function resetAdaptiveFeatureCache(): void {
  sessionCache = { ...DEFAULT_FLAGS };
  inFlightReadProbe = null;
  inFlightHintProbe = null;
  notifyListeners();
}

export function markHintFeatureOff(): void {
  if (!sessionCache.hint && sessionCache.probedHint) return;
  sessionCache = { ...sessionCache, hint: false, probedHint: true };
  notifyListeners();
}

export type ReadProbers = {
  mastery: (subjectId: string) => Promise<unknown>;
  plan: (subjectId: string) => Promise<unknown>;
  concepts: (subjectId: string) => Promise<unknown>;
};

export function isNotFoundError(err: unknown): boolean {
  if (err instanceof ApiHttpError) return err.status === 404;
  if (err && typeof err === 'object' && 'status' in err && (err as { status?: number }).status === 404) {
    return true;
  }
  const msg = err instanceof Error ? err.message.toLowerCase() : String(err).toLowerCase();
  return msg.includes('404') || msg.includes('not enabled');
}

export async function probeReadFeatures(
  subjectId: string,
  probers: ReadProbers = {
    mastery: (id) => api.adaptive.mastery(id),
    plan: (id) => api.adaptive.plan(id, 45),
    concepts: (id) => api.adaptive.concepts(id),
  }
): Promise<AdaptiveFeatureFlags> {
  if (IS_MOCK_API) {
    sessionCache = {
      ...sessionCache,
      mastery: true,
      plan: true,
      concepts: true,
      hint: true,
      probedReadEndpoints: true,
      probedHint: true,
    };
    notifyListeners();
    return sessionCache;
  }

  if (sessionCache.probedReadEndpoints) {
    return sessionCache;
  }
  if (!subjectId || !authStorage.getToken()) {
    return sessionCache;
  }
  if (inFlightReadProbe) {
    return inFlightReadProbe;
  }

  inFlightReadProbe = (async () => {
    const [mRes, pRes, cRes] = await Promise.allSettled([
      probers.mastery(subjectId),
      probers.plan(subjectId),
      probers.concepts(subjectId),
    ]);

    const masteryOn = mRes.status === 'fulfilled' ? true : !isNotFoundError(mRes.reason) ? sessionCache.mastery : false;
    const planOn = pRes.status === 'fulfilled' ? true : !isNotFoundError(pRes.reason) ? sessionCache.plan : false;
    const conceptsOn = cRes.status === 'fulfilled' ? true : !isNotFoundError(cRes.reason) ? sessionCache.concepts : false;

    sessionCache = {
      ...sessionCache,
      mastery: masteryOn,
      plan: planOn,
      concepts: conceptsOn,
      probedReadEndpoints: true,
    };
    notifyListeners();
    return sessionCache;
  })().finally(() => {
    inFlightReadProbe = null;
  });

  return inFlightReadProbe;
}

export async function probeHintFeature(
  hintCaller: () => Promise<unknown> = () =>
    api.tutor.hint({
      question_ref: {
        source: 'quiz',
        id: '00000000-0000-0000-0000-000000000000',
      },
      level: 1,
    })
): Promise<boolean> {
  if (IS_MOCK_API) {
    sessionCache = { ...sessionCache, hint: true, probedHint: true };
    notifyListeners();
    return true;
  }
  if (sessionCache.probedHint) {
    return sessionCache.hint;
  }
  if (!authStorage.getToken()) {
    return false;
  }
  if (inFlightHintProbe) {
    return inFlightHintProbe;
  }

  inFlightHintProbe = (async () => {
    let hintOn = false;
    try {
      await hintCaller();
      hintOn = true;
    } catch (err) {
      // When ENABLE_HINT_TUTOR is OFF, backend returns 404 "Hint tutor is not enabled".
      // When ENABLE_HINT_TUTOR is ON, probing the nil UUID returns 404 "Question not found.".
      const msg = err instanceof Error ? err.message.toLowerCase() : String(err).toLowerCase();
      if (isNotFoundError(err)) {
        hintOn = msg.includes('question not found');
      } else {
        hintOn = false;
      }
    }
    sessionCache = { ...sessionCache, hint: hintOn, probedHint: true };
    notifyListeners();
    return hintOn;
  })().finally(() => {
    inFlightHintProbe = null;
  });

  return inFlightHintProbe;
}
