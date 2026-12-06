import { api, ApiHttpError, IS_MOCK_API } from './api';
import { authStorage } from './auth';
import type { AdaptiveFeaturesResponse } from '../types';

export type AdaptiveFeatureFlags = {
  mastery: boolean;
  plan: boolean;
  concepts: boolean;
  hint: boolean;
  conceptTargetedPractice: boolean;
  probedReadEndpoints: boolean;
  probedHint: boolean;
};

const DEFAULT_FLAGS: AdaptiveFeatureFlags = {
  mastery: false,
  plan: false,
  concepts: false,
  hint: false,
  conceptTargetedPractice: false,
  probedReadEndpoints: false,
  probedHint: false,
};

let sessionCache: AdaptiveFeatureFlags = { ...DEFAULT_FLAGS };
let inFlightProbe: Promise<AdaptiveFeatureFlags> | null = null;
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
  inFlightProbe = null;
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

export type AdaptiveFeatureProbers = {
  features: () => Promise<AdaptiveFeaturesResponse>;
  readFallback?: ReadProbers;
  resolveSubjectId?: () => Promise<string | undefined>;
};

export function isNotFoundError(err: unknown): boolean {
  if (err instanceof ApiHttpError) return err.status === 404;
  if (err && typeof err === 'object' && 'status' in err && (err as { status?: number }).status === 404) {
    return true;
  }
  const msg = err instanceof Error ? err.message.toLowerCase() : String(err).toLowerCase();
  return msg.includes('404') || msg.includes('not enabled');
}

export async function probeAdaptiveFeatures(
  subjectId?: string,
  probers?: AdaptiveFeatureProbers
): Promise<AdaptiveFeatureFlags> {
  if (IS_MOCK_API) {
    sessionCache = {
      mastery: true,
      plan: true,
      concepts: true,
      hint: true,
      conceptTargetedPractice: true,
      probedReadEndpoints: true,
      probedHint: true,
    };
    notifyListeners();
    return sessionCache;
  }

  if (sessionCache.probedReadEndpoints && sessionCache.probedHint) {
    return sessionCache;
  }
  if (!authStorage.getToken()) {
    return sessionCache;
  }
  if (inFlightProbe) {
    return inFlightProbe;
  }

  const fetchFeatures = probers?.features ?? (() => api.adaptive.features());
  const readFallback: ReadProbers = probers?.readFallback ?? {
    mastery: (id) => api.adaptive.mastery(id),
    plan: (id) => api.adaptive.plan(id, 45),
    concepts: (id) => api.adaptive.concepts(id),
  };

  inFlightProbe = (async () => {
    try {
      const caps = await fetchFeatures();
      sessionCache = {
        mastery: Boolean(caps.mastery_gamification),
        plan: Boolean(caps.adaptive_plan),
        concepts: Boolean(caps.adaptive_plan),
        hint: Boolean(caps.hint_tutor),
        conceptTargetedPractice: Boolean(caps.concept_targeted_practice),
        probedReadEndpoints: true,
        probedHint: true,
      };
      notifyListeners();
      return sessionCache;
    } catch (err) {
      if (!isNotFoundError(err)) {
        return sessionCache;
      }

      // Fallback for older backends that do not expose GET /api/v1/adaptive/features
      let resolvedSubjId = subjectId;
      if (!resolvedSubjId && probers?.resolveSubjectId) {
        try {
          resolvedSubjId = await probers.resolveSubjectId();
        } catch {
          resolvedSubjId = undefined;
        }
      }
      if (!resolvedSubjId) {
        return sessionCache;
      }

      const [mRes, pRes, cRes] = await Promise.allSettled([
        readFallback.mastery(resolvedSubjId),
        readFallback.plan(resolvedSubjId),
        readFallback.concepts(resolvedSubjId),
      ]);

      const masteryOn = mRes.status === 'fulfilled' ? true : !isNotFoundError(mRes.reason) ? sessionCache.mastery : false;
      const planOn = pRes.status === 'fulfilled' ? true : !isNotFoundError(pRes.reason) ? sessionCache.plan : false;
      const conceptsOn = cRes.status === 'fulfilled' ? true : !isNotFoundError(cRes.reason) ? sessionCache.concepts : false;

      sessionCache = {
        mastery: masteryOn,
        plan: planOn,
        concepts: conceptsOn,
        hint: false,
        conceptTargetedPractice: false,
        probedReadEndpoints: true,
        probedHint: true,
      };
      notifyListeners();
      return sessionCache;
    }
  })().finally(() => {
    inFlightProbe = null;
  });

  return inFlightProbe;
}
