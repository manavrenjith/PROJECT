import { useEffect, useState } from 'react';
import { useApp } from '../store/AppContext';
import { api, IS_MOCK_API } from '../services/api';
import {
  getCachedAdaptiveFeatures,
  probeHintFeature,
  probeReadFeatures,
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
    let cancelled = false;

    async function runProbes() {
      if (options?.probeRead !== false && !getCachedAdaptiveFeatures().probedReadEndpoints) {
        let subjId = options?.subjectId;
        if (!subjId) {
          try {
            const res = await api.academic.getSubjects();
            subjId = res.items?.[0]?.id;
          } catch {
            subjId = undefined;
          }
        }
        if (subjId && !cancelled) {
          await probeReadFeatures(subjId);
        }
      }
      if (options?.probeHint && !getCachedAdaptiveFeatures().probedHint && !cancelled) {
        await probeHintFeature();
      }
    }

    runProbes();
    return () => {
      cancelled = true;
    };
  }, [isAuthenticated, options?.subjectId, options?.probeRead, options?.probeHint]);

  return flags;
}
