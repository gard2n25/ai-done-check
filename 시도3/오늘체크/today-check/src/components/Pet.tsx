import { createContext, useContext, useId, type ReactElement } from 'react';
import { MAX_STAGE, speciesOf, stageLabel } from '../lib/pet';
import { CostumeBack, CostumeFront } from './costumes';

type PetProps = {
  /** 0(알) ~ 4(다 자란 모습) */
  stage: number;
  /** 동물 종류. 알과 금 간 알은 종류와 상관없이 같다. */
  species?: string;
  /** 코스튬 단계(0 없음, 1~3). 다 자란 모습에서만 입는다. */
  costume?: number;
  size?: number;
  className?: string;
};

/** 종류별 색 팔레트. */
const Colors = createContext<Record<string, string>>({});

const BODY = '#ffd95a';
const BODY_DARK = '#ffc93c';
const BODY_LINE = '#f5c542';
const EGG = '#fff4d6';
const EGG_LINE = '#f0d596';
const BEAK = '#ff9f43';
const BLUSH = '#ffb3a7';
const INK = '#2b2b2b';

function Face({ y, spread = 11, big = false }: { y: number; spread?: number; big?: boolean }) {
  const r = big ? 5.5 : 5;
  return (
    <>
      <circle cx={60 - spread} cy={y} r={r} fill={INK} />
      <circle cx={60 + spread} cy={y} r={r} fill={INK} />
      <circle cx={60 - spread + 1.6} cy={y - 1.6} r={1.7} fill="#fff" />
      <circle cx={60 + spread + 1.6} cy={y - 1.6} r={1.7} fill="#fff" />
      <path d={`M54.5 ${y + 8} Q60 ${y + 3.5} 65.5 ${y + 8} Q60 ${y + 16} 54.5 ${y + 8} Z`} fill={BEAK} />
      <circle cx={60 - spread - 9} cy={y + 11} r={5.5} fill={BLUSH} opacity={0.75} />
      <circle cx={60 + spread + 9} cy={y + 11} r={5.5} fill={BLUSH} opacity={0.75} />
    </>
  );
}

function Feet({ y }: { y: number }) {
  return (
    <g stroke={BEAK} strokeWidth="3" strokeLinecap="round" fill="none">
      <path d={`M50 ${y} L50 ${y + 9} M44 ${y + 9} L56 ${y + 9}`} />
      <path d={`M70 ${y} L70 ${y + 9} M64 ${y + 9} L76 ${y + 9}`} />
    </g>
  );
}

const EGG_PATH = 'M60 20 C80 20 92 50 92 76 C92 96 78 108 60 108 C42 108 28 96 28 76 C28 50 40 20 60 20 Z';

function sparkle(x: number, y: number, r: number) {
  const k = r / 3;
  return `M${x} ${y - r} L${x + k} ${y - k} L${x + r} ${y} L${x + k} ${y + k} L${x} ${y + r} L${x - k} ${y + k} L${x - r} ${y} L${x - k} ${y - k} Z`;
}

/** 알 무늬: 종류마다 하나씩이다(새는 점, 고양이는 줄, 토끼는 별). */
function EggPattern({ type, color }: { type: 'dots' | 'stripes' | 'stars'; color: string }) {
  if (type === 'dots') {
    return (
      <g fill={color}>
        <circle cx="47" cy="58" r="5" />
        <circle cx="73" cy="76" r="6" />
        <circle cx="52" cy="90" r="4" />
        <circle cx="68" cy="44" r="3.5" />
        <circle cx="40" cy="78" r="3" />
      </g>
    );
  }
  if (type === 'stripes') {
    return (
      <g fill={color}>
        <rect x="20" y="48" width="80" height="7" />
        <rect x="20" y="66" width="80" height="7" />
        <rect x="20" y="84" width="80" height="7" />
      </g>
    );
  }
  return (
    <g fill={color}>
      <path d={sparkle(50, 56, 8)} />
      <path d={sparkle(74, 74, 9)} />
      <path d={sparkle(52, 90, 6)} />
      <path d={sparkle(68, 40, 5)} />
    </g>
  );
}

function Egg({ cracked, accent, base, pattern }: { cracked: boolean; accent: string; base: string; pattern: 'dots' | 'stripes' | 'stars' }) {
  const clipId = `egg-${useId().replace(/[^a-zA-Z0-9]/g, '')}`;
  return (
    <>
      <clipPath id={clipId}>
        <path d={EGG_PATH} />
      </clipPath>
      <path d={EGG_PATH} fill={base} />
      <g clipPath={`url(#${clipId})`}>
        <EggPattern type={pattern} color={accent} />
      </g>
      <path d={EGG_PATH} fill="none" stroke={accent} strokeWidth="3" />
      {cracked && (
        <path d="M30 68 L42 60 L50 72 L60 58 L70 72 L79 60 L90 68" stroke="#b8924a" strokeWidth="3" fill="none" strokeLinecap="round" strokeLinejoin="round" />
      )}
    </>
  );
}

function BabyBird() {
  const c = useContext(Colors);
  return (
    <>
      <circle cx="60" cy="70" r="28" fill={c.BODY} stroke={c.BODY_LINE} strokeWidth="2" />
      <path d="M58 43 Q55 34 62 32 Q60 38 65 43" stroke={c.BODY_LINE} strokeWidth="3" fill="none" strokeLinecap="round" />
      <Face y={66} spread={11} />
      <path
        d="M30 92 L38 98 L46 91 L54 99 L62 91 L70 99 L78 91 L86 98 L92 92 Q90 109 60 109 Q30 109 30 92 Z"
        fill={EGG}
        stroke={EGG_LINE}
        strokeWidth="2.5"
        strokeLinejoin="round"
      />
    </>
  );
}

function FluffyBird() {
  const c = useContext(Colors);
  return (
    <>
      <ellipse cx="28" cy="76" rx="8" ry="13" transform="rotate(-15 28 76)" fill={c.BODY_DARK} />
      <ellipse cx="92" cy="76" rx="8" ry="13" transform="rotate(15 92 76)" fill={c.BODY_DARK} />
      <Feet y={99} />
      <circle cx="60" cy="68" r="32" fill={c.BODY} stroke={c.BODY_LINE} strokeWidth="2" />
      <circle cx="42" cy="44" r="9" fill={c.BODY} />
      <circle cx="60" cy="37" r="10" fill={c.BODY} />
      <circle cx="78" cy="44" r="9" fill={c.BODY} />
      <Face y={64} spread={12} big />
    </>
  );
}

function GrownBird() {
  const c = useContext(Colors);
  return (
    <>
      <path d="M92 84 Q114 82 111 98 Q98 99 89 93 Z" fill={c.BODY_DARK} />
      <path d="M26 72 Q8 58 13 44 Q31 48 33 66 Z" fill={c.BODY_DARK} />
      <path d="M94 72 Q112 58 107 44 Q89 48 87 66 Z" fill={c.BODY_DARK} />
      <Feet y={99} />
      <ellipse cx="60" cy="68" rx="34" ry="32" fill={c.BODY} stroke={c.BODY_LINE} strokeWidth="2" />
      <path d="M48 40 Q46 22 55 28 Q60 16 66 28 Q76 22 72 40 Z" fill="#ff7a59" />
      <Face y={62} spread={12} big />
      <path d="M14 14 L16 20 L22 22 L16 24 L14 30 L12 24 L6 22 L12 20 Z" fill="#ffe37a" />
      <path d="M104 8 L105.5 12.5 L110 14 L105.5 15.5 L104 20 L102.5 15.5 L98 14 L102.5 12.5 Z" fill="#ffe37a" />
    </>
  );
}

const FUR = '#ffb877';
const FUR_DARK = '#f59a4d';
const FUR_LINE = '#eb8a3a';
const FUR_LIGHT = '#fff1e0';
const NOSE = '#ff8fa3';

function CatFace({ y, spread = 11, big = false }: { y: number; spread?: number; big?: boolean }) {
  const r = big ? 5.5 : 5;
  return (
    <>
      <circle cx={60 - spread} cy={y} r={r} fill={INK} />
      <circle cx={60 + spread} cy={y} r={r} fill={INK} />
      <circle cx={60 - spread + 1.6} cy={y - 1.6} r={1.7} fill="#fff" />
      <circle cx={60 + spread + 1.6} cy={y - 1.6} r={1.7} fill="#fff" />
      <path d={`M56.5 ${y + 6} L63.5 ${y + 6} L60 ${y + 10} Z`} fill={NOSE} />
      <path
        d={`M60 ${y + 10} Q60 ${y + 14} 55 ${y + 14} M60 ${y + 10} Q60 ${y + 14} 65 ${y + 14}`}
        stroke={INK}
        strokeWidth="1.8"
        fill="none"
        strokeLinecap="round"
      />
      <circle cx={60 - spread - 9} cy={y + 10} r={5.5} fill={BLUSH} opacity={0.75} />
      <circle cx={60 + spread + 9} cy={y + 10} r={5.5} fill={BLUSH} opacity={0.75} />
    </>
  );
}

function Whiskers({ y, spread }: { y: number; spread: number }) {
  const c = useContext(Colors);
  const x1 = 60 - spread - 14;
  const x2 = 60 + spread + 14;
  return (
    <g stroke={c.FUR_LINE} strokeWidth="1.8" strokeLinecap="round" fill="none">
      <path d={`M${x1} ${y + 7} L${x1 - 12} ${y + 4} M${x1} ${y + 11} L${x1 - 12} ${y + 13}`} />
      <path d={`M${x2} ${y + 7} L${x2 + 12} ${y + 4} M${x2} ${y + 11} L${x2 + 12} ${y + 13}`} />
    </g>
  );
}

function CatEars({ top, spread }: { top: number; spread: number }) {
  const c = useContext(Colors);
  const l = 60 - spread;
  const r = 60 + spread;
  return (
    <>
      <path d={`M${l - 12} ${top + 22} L${l - 8} ${top} L${l + 14} ${top + 12} Z`} fill={c.FUR} stroke={c.FUR_LINE} strokeWidth="2" strokeLinejoin="round" />
      <path d={`M${r + 12} ${top + 22} L${r + 8} ${top} L${r - 14} ${top + 12} Z`} fill={c.FUR} stroke={c.FUR_LINE} strokeWidth="2" strokeLinejoin="round" />
      <path d={`M${l - 6} ${top + 16} L${l - 4} ${top + 7} L${l + 6} ${top + 12} Z`} fill={BLUSH} />
      <path d={`M${r + 6} ${top + 16} L${r + 4} ${top + 7} L${r - 6} ${top + 12} Z`} fill={BLUSH} />
    </>
  );
}

function Stripes({ y }: { y: number }) {
  const c = useContext(Colors);
  return (
    <g stroke={c.FUR_DARK} strokeWidth="3" strokeLinecap="round" fill="none">
      <path d={`M60 ${y} L60 ${y + 7}`} />
      <path d={`M51 ${y + 2} L52 ${y + 8}`} />
      <path d={`M69 ${y + 2} L68 ${y + 8}`} />
    </g>
  );
}

function BabyCat() {
  const c = useContext(Colors);
  return (
    <>
      <CatEars top={36} spread={17} />
      <circle cx="60" cy="70" r="28" fill={c.FUR} stroke={c.FUR_LINE} strokeWidth="2" />
      <Stripes y={46} />
      <CatFace y={68} spread={11} />
      <path
        d="M30 92 L38 98 L46 91 L54 99 L62 91 L70 99 L78 91 L86 98 L92 92 Q90 109 60 109 Q30 109 30 92 Z"
        fill={EGG}
        stroke={EGG_LINE}
        strokeWidth="2.5"
        strokeLinejoin="round"
      />
    </>
  );
}

function FluffyCat() {
  const c = useContext(Colors);
  return (
    <>
      <path d="M90 92 Q112 90 108 68 Q106 60 100 64" stroke={c.FUR} strokeWidth="9" fill="none" strokeLinecap="round" />
      <ellipse cx="60" cy="90" rx="26" ry="18" fill={c.FUR} stroke={c.FUR_LINE} strokeWidth="2" />
      <ellipse cx="46" cy="105" rx="9" ry="6" fill={c.FUR_LIGHT} stroke={c.FUR_LINE} strokeWidth="2" />
      <ellipse cx="74" cy="105" rx="9" ry="6" fill={c.FUR_LIGHT} stroke={c.FUR_LINE} strokeWidth="2" />
      <CatEars top={22} spread={20} />
      <circle cx="60" cy="62" r="32" fill={c.FUR} stroke={c.FUR_LINE} strokeWidth="2" />
      <circle cx="30" cy="68" r="7" fill={c.FUR} />
      <circle cx="90" cy="68" r="7" fill={c.FUR} />
      <Stripes y={34} />
      <Whiskers y={60} spread={12} />
      <CatFace y={58} spread={12} big />
    </>
  );
}

function GrownCat() {
  const c = useContext(Colors);
  return (
    <>
      <path d="M92 90 Q116 88 112 62 Q110 52 102 58" stroke={c.FUR} strokeWidth="10" fill="none" strokeLinecap="round" />
      <path d="M112 62 Q110 52 102 58" stroke={c.FUR_DARK} strokeWidth="10" fill="none" strokeLinecap="round" />
      <ellipse cx="60" cy="90" rx="28" ry="19" fill={c.FUR} stroke={c.FUR_LINE} strokeWidth="2" />
      <ellipse cx="45" cy="106" rx="10" ry="6" fill={c.FUR_LIGHT} stroke={c.FUR_LINE} strokeWidth="2" />
      <ellipse cx="75" cy="106" rx="10" ry="6" fill={c.FUR_LIGHT} stroke={c.FUR_LINE} strokeWidth="2" />
      <CatEars top={18} spread={21} />
      <circle cx="60" cy="60" r="33" fill={c.FUR} stroke={c.FUR_LINE} strokeWidth="2" />
      <ellipse cx="60" cy="72" rx="16" ry="12" fill={c.FUR_LIGHT} />
      <Stripes y={30} />
      <Whiskers y={58} spread={12} />
      <CatFace y={56} spread={12} big />
      <path d="M14 14 L16 20 L22 22 L16 24 L14 30 L12 24 L6 22 L12 20 Z" fill="#ffe37a" />
      <path d="M104 8 L105.5 12.5 L110 14 L105.5 15.5 L104 20 L102.5 15.5 L98 14 L102.5 12.5 Z" fill="#ffe37a" />
    </>
  );
}

const BUN = '#fdf3f6';
const BUN_LINE = '#e8c3cf';
const BUN_INNER = '#ffc9d6';

function RabbitFace({ y, spread = 11, big = false }: { y: number; spread?: number; big?: boolean }) {
  const r = big ? 5.5 : 5;
  return (
    <>
      <circle cx={60 - spread} cy={y} r={r} fill={INK} />
      <circle cx={60 + spread} cy={y} r={r} fill={INK} />
      <circle cx={60 - spread + 1.6} cy={y - 1.6} r={1.7} fill="#fff" />
      <circle cx={60 + spread + 1.6} cy={y - 1.6} r={1.7} fill="#fff" />
      <ellipse cx="60" cy={y + 7} rx="3.2" ry="2.4" fill={NOSE} />
      <path
        d={`M60 ${y + 9} Q60 ${y + 14} 55 ${y + 14} M60 ${y + 9} Q60 ${y + 14} 65 ${y + 14}`}
        stroke={INK}
        strokeWidth="1.8"
        fill="none"
        strokeLinecap="round"
      />
      <circle cx={60 - spread - 9} cy={y + 10} r={5.5} fill={BLUSH} opacity={0.75} />
      <circle cx={60 + spread + 9} cy={y + 10} r={5.5} fill={BLUSH} opacity={0.75} />
    </>
  );
}

function RabbitEars({ base, spread, height, lean = 0 }: { base: number; spread: number; height: number; lean?: number }) {
  const c = useContext(Colors);
  const ear = (cx: number, tilt: number) => (
    <g transform={`rotate(${tilt} ${cx} ${base})`}>
      <ellipse cx={cx} cy={base - height / 2} rx="9" ry={height / 2} fill={c.BUN} stroke={c.BUN_LINE} strokeWidth="2" />
      <ellipse cx={cx} cy={base - height / 2 + 2} rx="4.5" ry={height / 2 - 6} fill={c.BUN_INNER} />
    </g>
  );
  return (
    <>
      {ear(60 - spread, -8 + lean)}
      {ear(60 + spread, 8 - lean)}
    </>
  );
}

function BabyRabbit() {
  const c = useContext(Colors);
  return (
    <>
      <RabbitEars base={52} spread={13} height={30} />
      <circle cx="60" cy="70" r="28" fill={c.BUN} stroke={c.BUN_LINE} strokeWidth="2" />
      <RabbitFace y={68} spread={11} />
      <path
        d="M30 92 L38 98 L46 91 L54 99 L62 91 L70 99 L78 91 L86 98 L92 92 Q90 109 60 109 Q30 109 30 92 Z"
        fill={EGG}
        stroke={EGG_LINE}
        strokeWidth="2.5"
        strokeLinejoin="round"
      />
    </>
  );
}

function FluffyRabbit() {
  const c = useContext(Colors);
  return (
    <>
      <circle cx="94" cy="92" r="9" fill="#fff" stroke={c.BUN_LINE} strokeWidth="2" />
      <ellipse cx="60" cy="90" rx="26" ry="18" fill={c.BUN} stroke={c.BUN_LINE} strokeWidth="2" />
      <ellipse cx="46" cy="105" rx="9" ry="6" fill="#fff" stroke={c.BUN_LINE} strokeWidth="2" />
      <ellipse cx="74" cy="105" rx="9" ry="6" fill="#fff" stroke={c.BUN_LINE} strokeWidth="2" />
      <RabbitEars base={42} spread={15} height={40} />
      <circle cx="60" cy="62" r="32" fill={c.BUN} stroke={c.BUN_LINE} strokeWidth="2" />
      <RabbitFace y={60} spread={12} big />
    </>
  );
}

function GrownRabbit() {
  const c = useContext(Colors);
  return (
    <>
      <circle cx="96" cy="90" r="10" fill="#fff" stroke={c.BUN_LINE} strokeWidth="2" />
      <ellipse cx="60" cy="90" rx="28" ry="19" fill={c.BUN} stroke={c.BUN_LINE} strokeWidth="2" />
      <ellipse cx="45" cy="106" rx="10" ry="6" fill="#fff" stroke={c.BUN_LINE} strokeWidth="2" />
      <ellipse cx="75" cy="106" rx="10" ry="6" fill="#fff" stroke={c.BUN_LINE} strokeWidth="2" />
      <RabbitEars base={40} spread={16} height={42} lean={3} />
      <circle cx="60" cy="60" r="33" fill={c.BUN} stroke={c.BUN_LINE} strokeWidth="2" />
      <path d="M44 34 Q60 22 76 34 Q60 30 44 34 Z" fill={c.BUN_INNER} />
      <RabbitFace y={58} spread={12} big />
      <path d="M14 14 L16 20 L22 22 L16 24 L14 30 L12 24 L6 22 L12 20 Z" fill="#ffe37a" />
      <path d="M104 8 L105.5 12.5 L110 14 L105.5 15.5 L104 20 L102.5 15.5 L98 14 L102.5 12.5 Z" fill="#ffe37a" />
    </>
  );
}

const PALETTES: Record<string, Record<string, string>> = {
  bird: { BODY, BODY_DARK, BODY_LINE },
  cat: { FUR, FUR_DARK, FUR_LINE, FUR_LIGHT },
  rabbit: { BUN, BUN_LINE, BUN_INNER },
};

/** 알 모양은 종류마다 다르다. */
const EGGS: Record<string, { accent: string; base: string; pattern: 'dots' | 'stripes' | 'stars' }> = {
  bird: { accent: '#f5b82e', base: '#fff4d6', pattern: 'dots' },
  cat: { accent: '#eb8a3a', base: '#fff1e0', pattern: 'stripes' },
  rabbit: { accent: '#e8a9bd', base: '#fff3f7', pattern: 'stars' },
};

/** 부화한 뒤(아기·솜털·다 자란) 단계의 종류별 그림. 새 동물은 여기에 추가한다. */
const HATCHED: Record<string, [() => ReactElement, () => ReactElement, () => ReactElement]> = {
  bird: [BabyBird, FluffyBird, GrownBird],
  cat: [BabyCat, FluffyCat, GrownCat],
  rabbit: [BabyRabbit, FluffyRabbit, GrownRabbit],
};

export function Pet({ stage, species, costume = 0, size = 120, className }: PetProps) {
  const safe = Math.min(Math.max(stage, 0), MAX_STAGE);
  const kind = speciesOf(species);
  const Hatched = safe >= 2 ? (HATCHED[kind.id] ?? HATCHED.bird)[safe - 2] : null;
  const egg = EGGS[kind.id] ?? EGGS.bird;
  const worn = safe === MAX_STAGE ? costume : 0;
  return (
    <svg
      className={className}
      width={size}
      height={size}
      viewBox="0 0 120 120"
      role="img"
      aria-label={stageLabel(safe, kind)}
    >
      <ellipse cx="60" cy="111" rx="26" ry="5" fill="#e5e8eb" />
      {safe <= 1 && <Egg cracked={safe === 1} accent={egg.accent} base={egg.base} pattern={egg.pattern} />}
      {worn > 0 && <CostumeBack costume={worn} />}
      {Hatched && (
        <Colors.Provider value={PALETTES[kind.id] ?? PALETTES.bird}>
          <Hatched />
        </Colors.Provider>
      )}
      {worn > 0 && <CostumeFront species={kind.id} costume={worn} />}
    </svg>
  );
}
