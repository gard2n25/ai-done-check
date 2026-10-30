import { Analytics, Notification, generateHapticFeedback } from '@apps-in-toss/web-framework';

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
 * 알림 동의 안내를 보여 줄지 여부. 첫 출시에서는 끈다.
 * 알림 템플릿은 앱이 출시(OPEN)된 뒤에야 만들 수 있어서, 출시 후 템플릿을 만들고
 * NOTIFICATION_TEMPLATE_CODE를 실제 코드로 바꾼 다음 true로 켠다.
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
