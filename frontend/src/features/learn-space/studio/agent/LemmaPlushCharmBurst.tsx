import React, { useMemo, useState } from 'react';
import { AnimatePresence, motion, useReducedMotion } from 'motion/react';

export interface LemmaPlushCharmBurstProps {
  burstTick: number;
  visible: boolean;
}

type CharmKind =
  | 'cocoa-mug'
  | 'holly-sprig'
  | 'lemma-pillow'
  | 'gold-star'
  | 'cream-cloud'
  | 'mini-berry';

interface CharmSlot {
  id: string;
  kind: CharmKind;
  /** Offset from logo center in px */
  x: number;
  y: number;
  rotate: number;
  scale: number;
  delay: number;
  bobAmp: number;
  bobDuration: number;
}

const BASE_SLOTS: CharmSlot[] = [
  {
    id: 'cocoa-left',
    kind: 'cocoa-mug',
    x: -178,
    y: 4,
    rotate: -9,
    scale: 1.02,
    delay: 0.02,
    bobAmp: 7,
    bobDuration: 4.2,
  },
  {
    id: 'holly-right',
    kind: 'holly-sprig',
    x: 176,
    y: 12,
    rotate: 11,
    scale: 0.98,
    delay: 0.06,
    bobAmp: 6,
    bobDuration: 4.8,
  },
  {
    id: 'pillow-tr',
    kind: 'lemma-pillow',
    x: 118,
    y: -58,
    rotate: 14,
    scale: 0.84,
    delay: 0.1,
    bobAmp: 5,
    bobDuration: 3.9,
  },
  {
    id: 'star-tl',
    kind: 'gold-star',
    x: -112,
    y: -60,
    rotate: -16,
    scale: 0.9,
    delay: 0.08,
    bobAmp: 6,
    bobDuration: 3.6,
  },
  {
    id: 'cloud-far-l',
    kind: 'cream-cloud',
    x: -268,
    y: -38,
    rotate: -5,
    scale: 0.78,
    delay: 0.14,
    bobAmp: 5,
    bobDuration: 5.1,
  },
  {
    id: 'berry-far-r',
    kind: 'mini-berry',
    x: 258,
    y: -44,
    rotate: 18,
    scale: 0.86,
    delay: 0.12,
    bobAmp: 6,
    bobDuration: 4.4,
  },
];

/* Tactile plush red hot-cocoa mug with stitched rim, whipped cream swirl, marshmallows & cinnamon stick */
const PlushCocoaMug: React.FC = () => (
  <svg
    viewBox="0 0 120 112"
    className="w-[88px] h-[82px] drop-shadow-[0_14px_20px_rgba(0,0,0,0.42)]"
    fill="none"
    aria-hidden="true"
  >
    <defs>
      <radialGradient id="mug-velvet" cx="38%" cy="32%" r="72%">
        <stop offset="0%" stopColor="#E14645" />
        <stop offset="52%" stopColor="#C4252B" />
        <stop offset="100%" stopColor="#7C1118" />
      </radialGradient>
      <linearGradient id="mug-handle" x1="0%" y1="0%" x2="100%" y2="100%">
        <stop offset="0%" stopColor="#DC3E3F" />
        <stop offset="65%" stopColor="#B81F26" />
        <stop offset="100%" stopColor="#7A1117" />
      </linearGradient>
      <radialGradient id="cocoa-liquid" cx="50%" cy="40%" r="60%">
        <stop offset="0%" stopColor="#6D442B" />
        <stop offset="100%" stopColor="#3B2113" />
      </radialGradient>
      <linearGradient id="cream-plush" x1="25%" y1="0%" x2="80%" y2="100%">
        <stop offset="0%" stopColor="#FFFFFF" />
        <stop offset="60%" stopColor="#F4EFE6" />
        <stop offset="100%" stopColor="#DDD3C2" />
      </linearGradient>
      <linearGradient id="cinnamon-grad" x1="0%" y1="0%" x2="100%" y2="100%">
        <stop offset="0%" stopColor="#B37043" />
        <stop offset="55%" stopColor="#8A4E27" />
        <stop offset="100%" stopColor="#5C3116" />
      </linearGradient>
      <radialGradient id="mallow-grad" cx="35%" cy="25%" r="75%">
        <stop offset="0%" stopColor="#FFFDF8" />
        <stop offset="70%" stopColor="#EFE5D4" />
        <stop offset="100%" stopColor="#D3C4AE" />
      </radialGradient>
    </defs>

    {/* Plush Handle */}
    <path
      d="M34 52 C10 47, 8 83, 35 88"
      stroke="url(#mug-handle)"
      strokeWidth="12"
      strokeLinecap="round"
    />
    <path
      d="M34 52 C10 47, 8 83, 35 88"
      stroke="#F7D8CE"
      strokeWidth="1.25"
      strokeDasharray="3.2 2.8"
      strokeLinecap="round"
      opacity="0.72"
    />

    {/* Cinnamon Stick tucked behind cream */}
    <g transform="rotate(-24 44 26)">
      <rect
        x="39"
        y="10"
        width="10.5"
        height="34"
        rx="4"
        fill="url(#cinnamon-grad)"
      />
      <ellipse cx="44.25" cy="11.5" rx="4.2" ry="2.2" fill="#C98A5D" />
      <ellipse cx="44.25" cy="11.5" rx="2.1" ry="1" fill="#4A240E" />
      <line
        x1="44"
        y1="15"
        x2="44"
        y2="40"
        stroke="#4F260F"
        strokeWidth="0.9"
        opacity="0.55"
      />
    </g>

    {/* Mug Body */}
    <path
      d="M31 44 C30 74, 34 99, 64 100 C94 99, 98 74, 97 44 Z"
      fill="url(#mug-velvet)"
    />
    {/* Soft fabric crease lines at base */}
    <path
      d="M47 89 C48 93, 49 96, 51 98"
      stroke="#5C0C11"
      strokeWidth="1.6"
      strokeLinecap="round"
      opacity="0.45"
    />
    <path
      d="M80 88 C79 92, 78 95, 76 98"
      stroke="#5C0C11"
      strokeWidth="1.6"
      strokeLinecap="round"
      opacity="0.42"
    />
    {/* Subtle velvet specular highlight */}
    <ellipse
      cx="49"
      cy="72"
      rx="9"
      ry="16"
      fill="#FFFFFF"
      opacity="0.09"
      transform="rotate(-8 49 72)"
    />

    {/* Mug Top Rim Lip */}
    <ellipse cx="64" cy="43" rx="34" ry="13.5" fill="#B51E25" />
    <ellipse cx="64" cy="42.5" rx="32" ry="11.5" fill="url(#cocoa-liquid)" />

    {/* Cream Stitched Seam Around Upper Mug */}
    <path
      d="M32 51 C44 60, 84 60, 96 51"
      stroke="#F9E0D4"
      strokeWidth="1.5"
      strokeDasharray="3.8 3"
      strokeLinecap="round"
      opacity="0.82"
    />
    <path
      d="M32 45 C44 53, 84 53, 96 45"
      stroke="#F9E0D4"
      strokeWidth="1"
      strokeDasharray="3 3"
      strokeLinecap="round"
      opacity="0.42"
    />

    {/* Marshmallows Ring */}
    <g>
      <rect x="37" y="34" width="12" height="10" rx="4.5" fill="url(#mallow-grad)" transform="rotate(-14 43 39)" />
      <rect x="46" y="39" width="12.5" height="10.5" rx="4.5" fill="url(#mallow-grad)" transform="rotate(-5 52 44)" />
      <rect x="59" y="40.5" width="12.5" height="10.5" rx="4.5" fill="url(#mallow-grad)" />
      <rect x="71" y="39" width="12" height="10" rx="4.5" fill="url(#mallow-grad)" transform="rotate(8 77 44)" />
      <rect x="79" y="33" width="11.5" height="9.5" rx="4.2" fill="url(#mallow-grad)" transform="rotate(15 85 37)" />
    </g>

    {/* Plush Whipped Cream Swirl */}
    <path
      d="M44 37 C43 29, 51 26, 64 26 C77 26, 85 29, 84 37 C84 42, 76 44, 64 44 C52 44, 44 42, 44 37 Z"
      fill="url(#cream-plush)"
    />
    <path
      d="M49 28 C48 21, 55 18, 64 18 C73 18, 80 21, 79 28 C78 32, 72 34, 64 34 C56 34, 49 32, 49 28 Z"
      fill="url(#cream-plush)"
    />
    <path
      d="M54 20 C54 13, 60 10, 64 5 C66 10, 74 13, 73 20 C72 24, 68 25, 63 25 C58 25, 54 23, 54 20 Z"
      fill="url(#cream-plush)"
    />
    {/* Soft Swirl Shadows */}
    <path
      d="M50 36 C56 39, 72 39, 78 35"
      stroke="#CFC2B0"
      strokeWidth="1.4"
      strokeLinecap="round"
      opacity="0.6"
    />
    <path
      d="M54 27 C59 29, 69 29, 74 26"
      stroke="#CFC2B0"
      strokeWidth="1.2"
      strokeLinecap="round"
      opacity="0.55"
    />
    {/* Tiny cocoa dust flecks */}
    <circle cx="62" cy="18" r="0.9" fill="#9E6E4D" opacity="0.55" />
    <circle cx="68" cy="23" r="0.8" fill="#9E6E4D" opacity="0.45" />
    <circle cx="57" cy="29" r="0.8" fill="#9E6E4D" opacity="0.45" />
  </svg>
);

/* Tactile plush holly leaves & glossy crimson berries sprig */
const PlushHollySprig: React.FC = () => (
  <svg
    viewBox="0 0 116 104"
    className="w-[82px] h-[74px] drop-shadow-[0_14px_20px_rgba(0,0,0,0.42)]"
    fill="none"
    aria-hidden="true"
  >
    <defs>
      <radialGradient id="holly-leaf-a" cx="35%" cy="30%" r="72%">
        <stop offset="0%" stopColor="#65966E" />
        <stop offset="55%" stopColor="#3D6B48" />
        <stop offset="100%" stopColor="#23452C" />
      </radialGradient>
      <radialGradient id="holly-leaf-b" cx="45%" cy="28%" r="72%">
        <stop offset="0%" stopColor="#5E8E66" />
        <stop offset="55%" stopColor="#35613F" />
        <stop offset="100%" stopColor="#1E3D26" />
      </radialGradient>
      <radialGradient id="holly-berry" cx="34%" cy="30%" r="70%">
        <stop offset="0%" stopColor="#FF6B6A" />
        <stop offset="48%" stopColor="#D8292F" />
        <stop offset="100%" stopColor="#801119" />
      </radialGradient>
    </defs>

    {/* Plush brown stem */}
    <path
      d="M66 64 L76 80"
      stroke="#6C462A"
      strokeWidth="6.5"
      strokeLinecap="round"
    />

    {/* Top-left leaf */}
    <path
      d="M54 54 C46 47, 36 46, 30 39 C34 32, 27 25, 22 22 C29 19, 31 12, 34 8 C41 13, 47 16, 52 15 C54 24, 59 35, 58 50 Z"
      fill="url(#holly-leaf-a)"
    />
    <path
      d="M53 49 C47 36, 40 26, 33 17"
      stroke="#23422A"
      strokeWidth="1.5"
      strokeLinecap="round"
      opacity="0.65"
    />
    <path
      d="M45 34 L36 33 M42 27 L48 22 M48 40 L40 41"
      stroke="#23422A"
      strokeWidth="1.1"
      strokeLinecap="round"
      opacity="0.5"
    />

    {/* Right leaf */}
    <path
      d="M62 54 C71 45, 76 34, 83 31 C90 32, 95 27, 102 25 C101 34, 106 39, 109 44 C101 49, 98 56, 97 64 C86 64, 75 64, 65 59 Z"
      fill="url(#holly-leaf-b)"
    />
    <path
      d="M68 55 C80 48, 91 41, 99 35"
      stroke="#1C3823"
      strokeWidth="1.5"
      strokeLinecap="round"
      opacity="0.65"
    />
    <path
      d="M81 47 L82 38 M88 43 L94 49 M75 51 L83 56"
      stroke="#1C3823"
      strokeWidth="1.1"
      strokeLinecap="round"
      opacity="0.5"
    />

    {/* Bottom-left leaf */}
    <path
      d="M58 60 C50 70, 46 80, 40 89 C32 87, 25 91, 18 93 C19 84, 15 79, 12 73 C21 69, 24 62, 27 56 C38 56, 48 56, 56 59 Z"
      fill="url(#holly-leaf-b)"
    />
    <path
      d="M53 62 C41 69, 32 76, 22 83"
      stroke="#1C3823"
      strokeWidth="1.5"
      strokeLinecap="round"
      opacity="0.65"
    />

    {/* Three Glossy Plush Red Berries */}
    <g>
      <circle cx="58" cy="48" r="10.2" fill="url(#holly-berry)" />
      <ellipse cx="55" cy="44" rx="3.2" ry="2" fill="#FFFFFF" opacity="0.34" transform="rotate(-24 55 44)" />

      <circle cx="50" cy="61" r="10.4" fill="url(#holly-berry)" />
      <ellipse cx="47" cy="57" rx="3.2" ry="2" fill="#FFFFFF" opacity="0.34" transform="rotate(-24 47 57)" />

      <circle cx="66" cy="60" r="10" fill="url(#holly-berry)" />
      <ellipse cx="63" cy="56" rx="3" ry="1.9" fill="#FFFFFF" opacity="0.34" transform="rotate(-24 63 56)" />
    </g>
  </svg>
);

/* Cozy terracotta plush Lemma angle pillow */
const PlushLemmaPillow: React.FC = () => (
  <svg
    viewBox="0 0 80 80"
    className="w-[58px] h-[58px] drop-shadow-[0_12px_18px_rgba(0,0,0,0.38)]"
    fill="none"
    aria-hidden="true"
  >
    <defs>
      <radialGradient id="lemma-felt" cx="32%" cy="28%" r="76%">
        <stop offset="0%" stopColor="#F5B297" />
        <stop offset="55%" stopColor="#DC7856" />
        <stop offset="100%" stopColor="#9C4327" />
      </radialGradient>
    </defs>
    <rect x="10" y="10" width="60" height="60" rx="20" fill="url(#lemma-felt)" />
    <rect
      x="15.5"
      y="15.5"
      width="49"
      height="49"
      rx="15"
      stroke="#FFF0E7"
      strokeWidth="1.25"
      strokeDasharray="3.5 2.8"
      opacity="0.7"
    />
    <path
      d="M50 27 L30 48 L51 48"
      stroke="#FFF7F2"
      strokeWidth="6.5"
      strokeLinecap="round"
      strokeLinejoin="round"
    />
  </svg>
);

/* Warm golden stitched felt star */
const PlushGoldStar: React.FC = () => (
  <svg
    viewBox="0 0 72 72"
    className="w-[52px] h-[52px] drop-shadow-[0_10px_16px_rgba(0,0,0,0.34)]"
    fill="none"
    aria-hidden="true"
  >
    <defs>
      <radialGradient id="star-felt" cx="35%" cy="28%" r="75%">
        <stop offset="0%" stopColor="#FFE599" />
        <stop offset="55%" stopColor="#E9B44C" />
        <stop offset="100%" stopColor="#B6761F" />
      </radialGradient>
    </defs>
    <path
      d="M36 9 C39 22, 50 33, 63 36 C50 39, 39 50, 36 63 C33 50, 22 39, 9 36 C22 33, 33 22, 36 9 Z"
      fill="url(#star-felt)"
    />
    <path
      d="M36 16 C38.5 25.5, 46.5 33.5, 56 36 C46.5 38.5, 38.5 46.5, 36 56 C33.5 46.5, 25.5 38.5, 16 36 C25.5 33.5, 33.5 25.5, 36 16 Z"
      stroke="#FFF7DC"
      strokeWidth="1.2"
      strokeDasharray="2.8 2.4"
      opacity="0.78"
    />
  </svg>
);

/* Soft cream plush note cloud */
const PlushCreamCloud: React.FC = () => (
  <svg
    viewBox="0 0 88 60"
    className="w-[62px] h-[44px] drop-shadow-[0_10px_16px_rgba(0,0,0,0.32)]"
    fill="none"
    aria-hidden="true"
  >
    <defs>
      <radialGradient id="cloud-felt" cx="38%" cy="25%" r="76%">
        <stop offset="0%" stopColor="#FFFFFF" />
        <stop offset="65%" stopColor="#F4ECE0" />
        <stop offset="100%" stopColor="#D7CABA" />
      </radialGradient>
    </defs>
    <path
      d="M24 47 C13 47, 8 38, 13 30 C13 21, 22 15, 32 18 C38 8, 55 9, 60 20 C70 18, 79 26, 76 36 C80 43, 73 48, 63 47 Z"
      fill="url(#cloud-felt)"
    />
    <line x1="28" y1="31" x2="54" y2="31" stroke="#CBBCA9" strokeWidth="2.4" strokeLinecap="round" />
    <line x1="28" y1="38" x2="46" y2="38" stroke="#CBBCA9" strokeWidth="2.4" strokeLinecap="round" />
  </svg>
);

/* Cute mini berry trio charm */
const PlushMiniBerry: React.FC = () => (
  <svg
    viewBox="0 0 56 56"
    className="w-[42px] h-[42px] drop-shadow-[0_10px_14px_rgba(0,0,0,0.35)]"
    fill="none"
    aria-hidden="true"
  >
    <defs>
      <radialGradient id="mini-berry-g" cx="35%" cy="30%" r="72%">
        <stop offset="0%" stopColor="#FF7A72" />
        <stop offset="52%" stopColor="#D62C31" />
        <stop offset="100%" stopColor="#7C1118" />
      </radialGradient>
    </defs>
    <circle cx="28" cy="20" r="10.5" fill="url(#mini-berry-g)" />
    <circle cx="19" cy="34" r="10.5" fill="url(#mini-berry-g)" />
    <circle cx="37" cy="34" r="10.5" fill="url(#mini-berry-g)" />
    <ellipse cx="25" cy="16" rx="3" ry="1.8" fill="#FFF" opacity="0.35" transform="rotate(-22 25 16)" />
    <ellipse cx="16" cy="30" rx="3" ry="1.8" fill="#FFF" opacity="0.35" transform="rotate(-22 16 30)" />
    <ellipse cx="34" cy="30" rx="3" ry="1.8" fill="#FFF" opacity="0.35" transform="rotate(-22 34 30)" />
  </svg>
);

function renderCharm(kind: CharmKind) {
  switch (kind) {
    case 'cocoa-mug':
      return <PlushCocoaMug />;
    case 'holly-sprig':
      return <PlushHollySprig />;
    case 'lemma-pillow':
      return <PlushLemmaPillow />;
    case 'gold-star':
      return <PlushGoldStar />;
    case 'cream-cloud':
      return <PlushCreamCloud />;
    case 'mini-berry':
      return <PlushMiniBerry />;
  }
}

export const LemmaPlushCharmBurst: React.FC<LemmaPlushCharmBurstProps> = ({
  burstTick,
  visible,
}) => {
  const prefersReducedMotion = useReducedMotion();
  const [poppedMap, setPoppedMap] = useState<Record<string, number>>({});

  // Slight deterministic scatter variation on each logo click
  const slots = useMemo(() => {
    const swing = burstTick % 2 === 0 ? 1 : -1;
    return BASE_SLOTS.map((s, idx) => ({
      ...s,
      x: s.x + (idx % 2 === 0 ? 10 : -8) * swing,
      y: s.y + (idx % 3 === 0 ? -7 : 5) * swing,
      rotate: s.rotate + (idx % 2 === 0 ? 5 : -6) * swing,
    }));
  }, [burstTick]);

  const handleCharmClick = (id: string) => {
    setPoppedMap((prev) => ({ ...prev, [id]: (prev[id] || 0) + 1 }));
  };

  return (
    <div
      className="pointer-events-none absolute inset-0 flex items-center justify-center overflow-visible z-20"
      aria-hidden={!visible}
    >
      <AnimatePresence>
        {visible &&
          slots.map((slot) => {
            const popCount = poppedMap[slot.id] || 0;
            return (
              <motion.button
                key={`${slot.id}-${burstTick}`}
                type="button"
                tabIndex={-1}
                aria-label="点击互动小挂件"
                onClick={() => handleCharmClick(slot.id)}
                initial={
                  prefersReducedMotion
                    ? { opacity: 0, x: slot.x, y: slot.y, scale: slot.scale }
                    : {
                        opacity: 0,
                        x: 0,
                        y: 6,
                        scale: 0.2,
                        rotate: slot.rotate * 0.4 - 22,
                      }
                }
                animate={
                  prefersReducedMotion
                    ? { opacity: 1, x: slot.x, y: slot.y, scale: slot.scale }
                    : {
                        opacity: 1,
                        x: slot.x,
                        y: [slot.y, slot.y - slot.bobAmp, slot.y + slot.bobAmp * 0.55, slot.y],
                        scale: slot.scale,
                        rotate: [
                          slot.rotate,
                          slot.rotate + 3.2,
                          slot.rotate - 2.6,
                          slot.rotate,
                        ],
                      }
                }
                exit={{
                  opacity: 0,
                  scale: 0.4,
                  y: slot.y - 12,
                  transition: { duration: 0.22 },
                }}
                transition={{
                  opacity: { duration: 0.25, delay: slot.delay },
                  x: {
                    type: 'spring',
                    stiffness: 195,
                    damping: 15,
                    delay: slot.delay,
                  },
                  scale: {
                    type: 'spring',
                    stiffness: 230,
                    damping: 14,
                    delay: slot.delay,
                  },
                  y: prefersReducedMotion
                    ? { duration: 0.2 }
                    : {
                        duration: slot.bobDuration,
                        repeat: Infinity,
                        ease: 'easeInOut',
                        delay: slot.delay + 0.18,
                      },
                  rotate: prefersReducedMotion
                    ? { duration: 0.2 }
                    : {
                        duration: slot.bobDuration + 0.6,
                        repeat: Infinity,
                        ease: 'easeInOut',
                        delay: slot.delay + 0.18,
                      },
                }}
                whileHover={{ scale: slot.scale * 1.14 }}
                whileTap={{ scale: slot.scale * 0.88, rotate: slot.rotate + 14 }}
                className="pointer-events-auto absolute cursor-pointer select-none focus:outline-none"
                style={{ transformOrigin: 'center center' }}
              >
                <motion.span
                  key={popCount}
                  className="block"
                  initial={popCount > 0 ? { scale: 0.78, rotate: -10 } : false}
                  animate={{ scale: 1, rotate: 0 }}
                  transition={{ type: 'spring', stiffness: 420, damping: 14 }}
                >
                  {renderCharm(slot.kind)}
                </motion.span>
              </motion.button>
            );
          })}
      </AnimatePresence>
    </div>
  );
};
