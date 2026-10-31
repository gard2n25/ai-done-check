import { Pet } from './Pet';
import { SPECIES } from '../lib/pet';

/** 도감 한 칸: 그 칸이 열리려면 도달해야 하는 단계와 그림에 쓰는 단계. */
const SLOTS = [
  { label: '알', reach: 0, stage: 0 },
  { label: '아기', reach: 2, stage: 2 },
  { label: '청소년', reach: 3, stage: 3 },
  { label: '성체', reach: 4, stage: 4 },
] as const;

/** 종류마다 4칸(알·아기·청소년·성체). 아직 못 만난 단계는 그 단계의 실제 모양 그림자로 둔다. */
export function Collection({ collection }: { collection: Record<string, number> }) {
  const reached = (id: string, reach: number) => (collection[id] ?? -1) >= reach;
  const foundOf = (id: string) => SLOTS.filter((s) => reached(id, s.reach)).length;
  const found = SPECIES.reduce((n, s) => n + foundOf(s.id), 0);
  return (
    <>
      <p className="progress" aria-live="polite">
        {found} / {SPECIES.length * SLOTS.length}칸 채웠어요
      </p>
      {SPECIES.map((sp) => (
        <section key={sp.id} className="dex-section" aria-label={sp.noun}>
          <h2 className="dex-title">
            {sp.noun} <span className="dex-count">{foundOf(sp.id)}/{SLOTS.length}</span>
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
          </ul>
        </section>
      ))}
      <p className="hint">동물이 자랄 때마다 도감 칸이 채워져요. 할 일을 지워도 그대로예요.</p>
    </>
  );
}
