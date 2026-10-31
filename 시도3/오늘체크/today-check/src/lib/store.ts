import { Storage } from '@apps-in-toss/web-framework';
import { addDays } from './date';
import { costumeOf } from './pet';

export type Item = {
  id: string;
  title: string;
  /** 이 할 일의 동물 종류. */
  species: string;
  /** 이 동물의 성장 일수(쉬어서 내려간 값은 다음 체크 때 반영). */
  growth: number;
  /** 이 동물의 성장 일수가 마지막으로 오른 날. */
  lastGrowthDay: string | null;
  bestStage: number;
};

export type State = {
  items: Item[];
  /** 날짜 키 → 그날 체크한 항목 id. 1개 이상 체크한 날만 키가 있다. */
  checks: Record<string, string[]>;
  noticeSeen: boolean;
  agreementAsked: boolean;
  streak7Logged: boolean;
  /** 전면 광고를 마지막으로 보여 준 날짜 키 (하루 1회 제한). */
  adShownOn: string | null;
  bestStreak: number;
  /** 도감. 동물 종류 → 그 종류로 도달한 가장 높은 단계(알이면 0). 할 일을 지워도 남는다. */
  collection: Record<string, number>;
  /** 얻은 코스튬. 동물 종류 → 그 종류로 얻은 가장 높은 코스튬 단계(1~3). */
  costumes: Record<string, number>;
};

export const EMPTY_STATE: State = {
  items: [],
  checks: {},
  noticeSeen: false,
  agreementAsked: false,
  streak7Logged: false,
  adShownOn: null,
  bestStreak: 0,
  collection: {},
  costumes: {},
};

const KEY = 'today-check:v1';

// 토스 앱 안에서는 Storage, 그 밖(브라우저 개발)에서는 localStorage로 폴백한다.
export async function loadState(): Promise<State> {
  let raw: string | null = null;
  try {
    raw = await Storage.getItem(KEY);
  } catch {
    try {
      raw = localStorage.getItem(KEY);
    } catch {
      raw = null;
    }
  }
  if (!raw) return EMPTY_STATE;
  try {
    const parsed = JSON.parse(raw) as Partial<State>;
    // 이전 버전에서 저장한 항목에는 동물 정보가 없어서 기본값으로 채운다.
    const stored = (parsed.items ?? []) as Array<Pick<Item, 'id' | 'title'> & Partial<Item>>;
    const items: Item[] = stored.map((i) => ({
      id: i.id,
      title: i.title,
      species: i.species ?? 'bird',
      growth: i.growth ?? 0,
      lastGrowthDay: i.lastGrowthDay ?? null,
      bestStage: i.bestStage ?? 0,
    }));
    // 도감이 생기기 전에 키우던 동물도 도감에 넣는다.
    const collection: Record<string, number> = {};
    for (const [k, v] of Object.entries(parsed.collection ?? {})) {
      if (typeof v === 'number' && !k.includes(':')) collection[k] = v;
    }
    const costumes: Record<string, number> = {};
    for (const [k, v] of Object.entries(parsed.costumes ?? {})) {
      if (typeof v === 'number') costumes[k] = v;
    }
    for (const i of items) {
      collection[i.species] = Math.max(collection[i.species] ?? 0, i.bestStage);
      const tier = costumeOf(i.growth);
      if (tier > 0) costumes[i.species] = Math.max(costumes[i.species] ?? 0, tier);
    }
    return { ...EMPTY_STATE, ...parsed, items, collection, costumes };
  } catch {
    return EMPTY_STATE;
  }
}

export async function saveState(state: State): Promise<void> {
  const raw = JSON.stringify(state);
  try {
    await Storage.setItem(KEY, raw);
  } catch {
    try {
      localStorage.setItem(KEY, raw);
    } catch {
      /* 저장 실패는 조용히 넘긴다 — 다음 변경 때 다시 시도된다 */
    }
  }
}

/**
 * 연속 일수: 1개 이상 체크한 날이 이어진 길이.
 * 오늘 아직 체크 전이면 어제까지의 연속을 그대로 보여 준다(오늘이 끝나야 끊김).
 */
export function computeStreak(checks: Record<string, string[]>, today: string): number {
  let day = checks[today]?.length ? today : addDays(today, -1);
  let n = 0;
  while (checks[day]?.length) {
    n += 1;
    day = addDays(day, -1);
  }
  return n;
}

export function newId(): string {
  return `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 7)}`;
}
