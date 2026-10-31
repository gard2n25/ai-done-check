import type { ReactElement } from 'react';

/** 코스튬 이름. 종류마다 3단계(성체로 7일·30일·100일 유지)에 하나씩 있다. */
export const COSTUME_NAMES: Record<string, [string, string, string]> = {
  bird: ['목도리', '마법사 모자', '왕관과 망토'],
  cat: ['리본', '선글라스', '왕관과 망토'],
  rabbit: ['꽃핀', '나비넥타이', '왕관과 망토'],
};

const GOLD = '#ffc93c';
const GOLD_LINE = '#e0a800';
const RED = '#e8505b';

/** 단계 3의 망토는 동물 뒤에 깔린다. */
function Cape() {
  return <path d="M30 66 Q16 108 38 113 L82 113 Q104 108 90 66 Z" fill="#d63031" stroke="#b02a2b" strokeWidth="2" strokeLinejoin="round" />;
}

function Crown({ x, y }: { x: number; y: number }) {
  return (
    <g transform={`translate(${x} ${y})`}>
      <path d="M-11 14 L-11 0 L-5.5 6 L0 -4 L5.5 6 L11 0 L11 14 Z" fill={GOLD} stroke={GOLD_LINE} strokeWidth="2" strokeLinejoin="round" />
      <circle cx="0" cy="9" r="2.6" fill={RED} />
    </g>
  );
}

function Bow({ x, y, color, size = 1 }: { x: number; y: number; color: string; size?: number }) {
  const s = 12 * size;
  return (
    <g>
      <path d={`M${x} ${y} L${x - s} ${y - s * 0.7} L${x - s} ${y + s * 0.7} Z`} fill={color} />
      <path d={`M${x} ${y} L${x + s} ${y - s * 0.7} L${x + s} ${y + s * 0.7} Z`} fill={color} />
      <circle cx={x} cy={y} r={3.8 * size} fill={color} stroke="#fff" strokeWidth="1.2" />
    </g>
  );
}

function Flower({ x, y }: { x: number; y: number }) {
  return (
    <g>
      {[0, 72, 144, 216, 288].map((a) => (
        <circle key={a} cx={x + 6 * Math.cos((a * Math.PI) / 180)} cy={y + 6 * Math.sin((a * Math.PI) / 180)} r="4.6" fill="#ff8fb1" />
      ))}
      <circle cx={x} cy={y} r="3.6" fill="#ffd95a" />
    </g>
  );
}

const FRONT: Record<string, [() => ReactElement, () => ReactElement, () => ReactElement]> = {
  bird: [
    () => (
      <g>
        <path d="M33 86 Q60 102 87 86 L85 95 Q60 111 35 95 Z" fill={RED} />
        <path d="M72 100 L83 99 L85 113 L74 114 Z" fill={RED} />
      </g>
    ),
    () => (
      <g>
        <path d="M42 44 L60 2 L78 44 Z" fill="#6c5ce7" />
        <ellipse cx="60" cy="44" rx="27" ry="6" fill="#5b4bd0" />
        <path d="M60 18 L61.8 22.6 L66.6 23 L62.9 26.2 L64.1 31 L60 28.4 L55.9 31 L57.1 26.2 L53.4 23 L58.2 22.6 Z" fill={GOLD} />
      </g>
    ),
    () => <Crown x={60} y={22} />,
  ],
  cat: [
    () => <Bow x={86} y={36} color="#ff6b9a" />,
    () => (
      <g>
        <rect x="37" y="48" width="21" height="15" rx="6" fill="#222" />
        <rect x="62" y="48" width="21" height="15" rx="6" fill="#222" />
        <path d="M58 53 L62 53 M37 52 L29 49 M83 52 L91 49" stroke="#222" strokeWidth="2.4" strokeLinecap="round" fill="none" />
        <path d="M41 51 L46 51 M66 51 L71 51" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" opacity="0.6" />
      </g>
    ),
    () => <Crown x={60} y={17} />,
  ],
  rabbit: [
    () => <Flower x={82} y={44} />,
    () => (
      <g>
        <Bow x={60} y={96} color={RED} size={1.05} />
      </g>
    ),
    () => <Crown x={60} y={26} />,
  ],
};

/** 동물 뒤에 그리는 코스튬(망토). 없으면 null. */
export function CostumeBack({ costume }: { costume: number }) {
  return costume === 3 ? <Cape /> : null;
}

/** 동물 위에 그리는 코스튬. costume은 1~3. */
export function CostumeFront({ species, costume }: { species: string; costume: number }) {
  const set = FRONT[species] ?? FRONT.bird;
  const Item = costume >= 1 && costume <= 3 ? set[costume - 1] : null;
  return Item ? <Item /> : null;
}
