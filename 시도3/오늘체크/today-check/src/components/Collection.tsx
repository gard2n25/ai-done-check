import { COSTUME_NAMES } from './costumes';
import { Pet } from './Pet';
import { SPECIES } from '../lib/pet';

/** 도감 칸. `reach`는 그 칸이 열리는 단계, `costume`은 그림에 입히는 코스튬 단계다. */
const SLOTS = [
  { label: '알', reach: 0, stage: 0, costume: 0 },
  { label: '아기', reach: 2, stage: 2, costume: 0 },
  { label: '청소년', reach: 3, stage: 3, costume: 0 },
  { label: '성체', reach: 4, stage: 4, costume: 0 },
] as const;

const COSTUME_TIERS = [1, 2, 3] as const;
const SLOT_COUNT = SLOTS.length + COSTUME_TIERS.length;

/**
 * 종류마다 칸이 7개다(알·아기·청소년·성체, 코스튬 3개). 아직 못 만난 칸은 실제 모양 그림자로 둔다.
 * 코스튬을 얻는 조건은 알리지 않는다.
 */
export function Collection({
  collection,
  costumes,
}: {
  collection: Record<string, number>;
  costumes: Record<string, number>;
}) {
  const reached = (id: string, reach: number) => (collection[id] ?? -1) >= reach;
  const foundOf = (id: string) =>
    SLOTS.filter((s) => reached(id, s.reach)).length + COSTUME_TIERS.filter((t) => (costumes[id] ?? 0) >= t).length;
  const found = SPECIES.reduce((n, s) => n + foundOf(s.id), 0);
  return (
    <>
      <p className="progress" aria-live="polite">
        {found} / {SPECIES.length * SLOT_COUNT}칸 채웠어요
      </p>
      {SPECIES.map((sp) => (
        <section key={sp.id} className="dex-section" aria-label={sp.noun}>
          <h2 className="dex-title">
            {sp.noun} <span className="dex-count">{foundOf(sp.id)}/{SLOT_COUNT}</span>
          </h2>
          <ul className="dex-grid">
            {SLOTS.map((slot) => {
              const seen = reached(sp.id, slot.reach);
              return (
                <li className={`dex-cell${seen ? '' : ' is-unseen'}`} key={slot.label}>
                  <Pet stage={slot.stage} species={sp.id} size={56} className="pet" />
                  <span className="dex-cap">{seen ? slot.label : '?'}</span>
                </li>
              );
            })}
            {COSTUME_TIERS.map((tier) => {
              const seen = (costumes[sp.id] ?? 0) >= tier;
              return (
                <li className={`dex-cell${seen ? '' : ' is-unseen'}`} key={`costume-${tier}`}>
                  <Pet stage={4} costume={tier} species={sp.id} size={56} className="pet" />
                  <span className="dex-cap">{seen ? (COSTUME_NAMES[sp.id] ?? COSTUME_NAMES.bird)[tier - 1] : '?'}</span>
                </li>
              );
            })}
          </ul>
        </section>
      ))}
      <p className="hint">동물이 자랄 때마다 도감 칸이 채워져요. 할 일을 지워도 그대로예요.</p>
    </>
  );
}
