import { Analytics, Notification, Share, generateHapticFeedback } from '@apps-in-toss/web-framework';

/**
 * 알림 동의 요청에 쓰는 템플릿 코드.
 * 콘솔(푸시알림)에서 만든 기능성 템플릿의 코드다. 콘솔이 앱 이름(`today-check-`)을 앞에 붙인다.
 */
export const NOTIFICATION_TEMPLATE_CODE = 'today-check-daily';

/** 핵심 지표용 이벤트. 로깅 실패가 화면 동작을 막지 않게 모든 오류를 삼킨다. */
export function logEvent(name: string, params: Record<string, string | number | boolean> = {}): void {
  try {
    Promise.resolve(Analytics.log({ log_name: name, log_type: 'event', params })).catch(() => {});
  } catch {
    /* 미지원 환경 */
  }
}

export function tapHaptic(): void {
  try {
    Promise.resolve(generateHapticFeedback({ type: 'tickWeak' })).catch(() => {});
  } catch {
    /* 미지원 환경 */
  }
}

export type AgreementOutcome = 'newAgreement' | 'alreadyAgreed' | 'agreementRejected' | 'unsupported' | 'error';

/**
 * 알림 동의 안내를 보여 줄지 여부. 알림 템플릿은 앱이 출시(OPEN)된 뒤에야 만들 수 있어서
 * 첫 출시에서는 껐고, 템플릿을 만든 지금은 켠다.
 */
export const NOTIFICATION_ENABLED = true;

export function isAgreementSupported(): boolean {
  if (!NOTIFICATION_ENABLED) return false;
  try {
    return Notification.requestAgreement.isSupported();
  } catch {
    return false;
  }
}

export function requestAgreement(done: (outcome: AgreementOutcome) => void): void {
  if (!isAgreementSupported()) {
    done('unsupported');
    return;
  }
  let cleanup: (() => void) | undefined;
  let finished = false;
  const finish = (outcome: AgreementOutcome) => {
    if (finished) return;
    finished = true;
    cleanup?.();
    done(outcome);
  };
  try {
    cleanup = Notification.requestAgreement({
      options: { templateCode: NOTIFICATION_TEMPLATE_CODE },
      onEvent: (result) => finish(result.type),
      onError: () => finish('error'),
    });
    if (finished) cleanup?.();
  } catch {
    finish('error');
  }
}

/** 공유 링크가 열리는 곳: 앱의 첫 화면. 앱 이름은 앱인토스 콘솔의 appName과 같다. */
const SHARE_PATH = 'intoss://today-check';

/** 공유 시트를 열어 문구와 앱 링크를 보낸다. 시트를 열었으면 true, 실패하면 false. */
export async function shareProgress(message: string): Promise<boolean> {
  try {
    const link = await Share.createLink({ path: SHARE_PATH });
    await Share.sendMessage({ message: `${message}
${link}` });
    return true;
  } catch {
    return false;
  }
}
