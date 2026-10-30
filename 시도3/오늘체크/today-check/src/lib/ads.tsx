import { TossAds, loadFullScreenAd, showFullScreenAd } from '@apps-in-toss/web-framework';
import { useCallback, useEffect, useRef, useState } from 'react';

/**
 * 광고 그룹 ID. 개발 서버(`npm run dev`)에서는 테스트 ID, 빌드(출시용)에서는 콘솔에서 발급받은 실제 ID를 쓴다.
 * 개발 중 실제 ID를 쓰면 정책 위반이고, 출시용 번들에 테스트 ID가 있으면 검토에서 반려된다.
 */
export const BANNER_AD_GROUP_ID = import.meta.env.PROD ? 'ait.v2.live.b8b947f008654fa9' : 'ait-ad-test-banner-id';
export const INTERSTITIAL_AD_GROUP_ID = import.meta.env.PROD
  ? 'ait.v2.live.a3cb836d639040d2'
  : 'ait-ad-test-interstitial-id';

let adsInit: Promise<boolean> | null = null;

/** 배너 SDK는 앱 전체에서 한 번만 초기화한다. */
function initAds(): Promise<boolean> {
  if (!adsInit) {
    adsInit = new Promise<boolean>((resolve) => {
      try {
        if (!TossAds.initialize.isSupported()) {
          resolve(false);
          return;
        }
        TossAds.initialize({
          callbacks: {
            onInitialized: () => resolve(true),
            onInitializationFailed: () => resolve(false),
          },
        });
      } catch {
        resolve(false);
      }
    });
  }
  return adsInit;
}

/**
 * 전면 광고. 앱 시작 때 미리 로드해 두고, 보여 준 뒤에는 다음 광고를 다시 로드한다.
 * `settled`는 로드가 끝났거나(성공·실패) 시간이 지났다는 뜻이다 — 배너 로드를 이 뒤로 미뤄
 * 광고 그룹을 한 번에 하나씩 순차로 로드한다.
 */
export function useInterstitial() {
  const [ready, setReady] = useState(false);
  const [settled, setSettled] = useState(false);
  const unregister = useRef<(() => void) | undefined>(undefined);

  const load = useCallback(() => {
    try {
      if (!loadFullScreenAd.isSupported()) {
        setSettled(true);
        return;
      }
      unregister.current?.();
      unregister.current = loadFullScreenAd({
        options: { adGroupId: INTERSTITIAL_AD_GROUP_ID },
        onEvent: (event) => {
          if (event.type === 'loaded') {
            setReady(true);
            setSettled(true);
          }
        },
        onError: () => setSettled(true),
      });
    } catch {
      setSettled(true);
    }
  }, []);

  useEffect(() => {
    load();
    const timer = setTimeout(() => setSettled(true), 8000);
    return () => {
      clearTimeout(timer);
      unregister.current?.();
    };
  }, [load]);

  /** 광고를 보여 주고, 닫히거나 실패하면 `done`을 부른다. 준비가 안 됐으면 바로 `done`. */
  const show = useCallback(
    (done: () => void) => {
      if (!ready) {
        done();
        return;
      }
      let finished = false;
      const finish = () => {
        if (finished) return;
        finished = true;
        setReady(false);
        load();
        done();
      };
      try {
        showFullScreenAd({
          options: { adGroupId: INTERSTITIAL_AD_GROUP_ID },
          onEvent: (event) => {
            if (event.type === 'dismissed' || event.type === 'failedToShow') finish();
          },
          onError: finish,
        });
      } catch {
        finish();
      }
    },
    [ready, load],
  );

  return { ready, settled, show };
}

/** 배너 광고. 지원되지 않거나 광고가 없으면 자리를 차지하지 않는다. */
export function BannerAd({ enabled }: { enabled: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  const [ready, setReady] = useState(false);
  const [hidden, setHidden] = useState(false);

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    initAds().then((ok) => {
      if (cancelled) return;
      if (ok) setReady(true);
      else setHidden(true);
    });
    return () => {
      cancelled = true;
    };
  }, [enabled]);

  useEffect(() => {
    if (!ready || !ref.current) return;
    let attached: { destroy: () => void } | undefined;
    try {
      attached = TossAds.attachBanner(BANNER_AD_GROUP_ID, ref.current, {
        theme: 'light',
        tone: 'grey',
        variant: 'card',
        callbacks: {
          onNoFill: () => setHidden(true),
          onAdFailedToRender: () => setHidden(true),
        },
      });
    } catch {
      setHidden(true);
    }
    return () => attached?.destroy();
  }, [ready]);

  if (!enabled || hidden) return null;
  return <div ref={ref} className="banner-slot" />;
}
