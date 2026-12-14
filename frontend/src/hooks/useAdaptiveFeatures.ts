import { useEffect, useState } from 'react';
import { useApp } from '../store/AppContext';
import { api, IS_MOCK_API } from '../services/api';
import {
  getCachedAdaptiveFeatures,
  probeAdaptiveFeatures,
  subscribeAdaptiveFeatures,
  type AdaptiveFeatureFlags,
} from '../services/adaptiveFeatures';

export function useAdaptiveFeatures(options?: {
  subjectId?: string;
  probeRead?: boolean;
  probeHint?: boolean;
}): AdaptiveFeatureFlags {
  const { isAuthenticated } = useApp();
  const [flags, setFlags] = useState<AdaptiveFeatureFlags>(() => getCachedAdaptiveFeatures());

  useEffect(() => {
    return subscribeAdaptiveFeatures(() => {
      setFlags({ ...getCachedAdaptiveFeatures() });
    });
  }, []);

  useEffect(() => {
    if (!isAuthenticated && !IS_MOCK_API) return;
    if (options?.probeRead === false && !options?.probeHint) return;
    const cached = getCachedAdaptiveFeatures();
    if (cached.probedReadEndpoints && cached.probedHint) return;

    let cancelled = false;
    async function run() {
      if (cancelled) return;
      await probeAdaptiveFeatures(options?.subjectId, {
        features: () => api.adaptive.features(),
        resolveSubjectId: async () => {
          const res = await api.academic.getSubjects();
          return res.items?.[0]?.id;
        },
      });
    }
    run();
    return () => {
      cancelled = true;
    };
  }, [isAuthenticated, options?.subjectId, options?.probeRead, options?.probeHint]);

  return flags;
}
