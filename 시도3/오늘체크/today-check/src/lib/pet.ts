import { diffDays } from './date';

export type Species = { id: string; noun: string };

/** 동물 목록. 새 동물을 추가하려면 여기와 Pet.tsx의 그림을 함께 늘린다. */
export const SPECIES: Species[] = [
  { id: 'bird', noun: '새' },
  { id: 'cat', noun: '고양이' },
  { id: 'rabbit', noun: '토끼' },
];

export function speciesOf(id: string | undefined): Species {
  return SPECIES.find((s) => s.id === id) ?? SPECIES[0];
}

function pickRandom<T>(list: T[]): T {
  return list[Math.floor(Math.random() * list.length)];
}

/** 값이 가장 적게 쓰인 후보들 중에서 하나를 무작위로 고른다. 안 쓴 것이 있으면 그것부터 나온다. */
function leastUsed<T>(candidates: T[], countOf: (c: T) => number): T {
  const min = Math.min(...candidates.map(countOf));
  return pickRandom(candidates.filter((c) => countOf(c) === min));
}

type Look = { species: string };

/**
 * 새 동물의 종류를 정한다. 지금 키우는 동물과 겹치지 않는 종류를 먼저 고르고,
 * 모두 한 번씩 나온 뒤에야 겹치게 한다. species를 주면 그 종류로 정한다.
 */
export function pickLook(owned: Look[], species?: string): Look {
  const kind = species
    ? speciesOf(species)
    : leastUsed(SPECIES, (s) => owned.filter((o) => o.species === s.id).length);
  return { species: kind.id };
}

/** 단계별로 올라가는 성장 일수. 알과 금 간 알은 모든 동물이 같다. */
const GROWTH_FROM = [0, 3, 7, 14, 30] as const;
const HATCHED_PREFIX = ['아기', '솜털', '다 자란'] as const;

export const MAX_STAGE = GROWTH_FROM.length - 1;

/** 성체가 된 뒤 유지한 일수가 이 값에 닿을 때마다 코스튬이 하나씩 열린다. 조건은 화면에 알리지 않는다. */
const COSTUME_AFTER = [7, 30, 100] as const;

/** 성장 일수 → 입을 수 있는 코스튬 단계(0 없음, 1~3). 성체가 아니면 0. */
export function costumeOf(growth: number): number {
  if (stageOf(growth) < MAX_STAGE) return 0;
  const kept = growth - GROWTH_FROM[MAX_STAGE];
  return COSTUME_AFTER.filter((d) => kept >= d).length;
}

/** 성장 일수 → 단계 번호(0부터). */
export function stageOf(growth: number): number {
  let stage = 0;
  GROWTH_FROM.forEach((from, i) => {
    if (growth >= from) stage = i;
  });
  return stage;
}

export function stageLabel(stage: number, species: Species): string {
  if (stage <= 0) return '알';
  if (stage === 1) return '금 간 알';
  return `${HATCHED_PREFIX[Math.min(stage, MAX_STAGE) - 2]} ${species.noun}`;
}

/** 체크하지 않은 날이 3일 이상이면 한 단계 내려간다. 1~2일은 그대로. 두 단계 이상은 없다. */
export function stagesDown(missedDays: number): number {
  return missedDays >= 3 ? 1 : 0;
}

/**
 * 그 항목이 마지막으로 성장한 날 이후 오늘 전까지 체크 없이 지난 날 수.
 * 오늘 아직 체크 전이라도 어제까지 지난 날만 센다.
 */
export function missedDays(lastGrowthDay: string | null, today: string): number {
  if (!lastGrowthDay) return 0;
  return Math.max(0, diffDays(lastGrowthDay, today) - 1);
}

/** 쉬는 날을 반영한 성장 일수. 내려간 단계의 시작 일수로 돌아간다. */
export function effectiveGrowth(growth: number, missed: number): number {
  const stage = stageOf(growth);
  const target = Math.max(0, stage - stagesDown(missed));
  return target === stage ? growth : GROWTH_FROM[target];
}

/** 다음 단계까지 남은 일수. 마지막 단계면 null. */
export function daysToNext(growth: number): number | null {
  const next = GROWTH_FROM[stageOf(growth) + 1];
  return next === undefined ? null : next - growth;
}
