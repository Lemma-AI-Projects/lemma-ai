import { useCallback, useEffect, useMemo, useRef, type PointerEvent as ReactPointerEvent } from 'react';

interface LiquidJellyState {
  hover: number;
  targetHover: number;
  press: number;
  targetPress: number;
  stress: number;
  jx: number; // 0..100
  jy: number; // 0..100
  targetJx: number;
  targetJy: number;
  px: number; // -1..1
  py: number; // -1..1
  targetPx: number;
  targetPy: number;
  scale: number;
  vScale: number;
  tremorAmp: number;
  tremorPhase: number;
  rotX: number;
  rotY: number;
  vRotX: number;
  vRotY: number;
  angleDeg: number;
  running: boolean;
}

function clamp(v: number, min: number, max: number) {
  return Math.max(min, Math.min(max, v));
}

export interface LiquidJellyOptions {
  /** Max 3D tilt in degrees during press/hover (smaller for wide capsules) */
  maxTiltDeg?: number;
  /** Press indentation scale depth (e.g. 0.045 -> 0.955 scale on press) */
  pressSquish?: number;
  /** Release micro-tremor amplitude (e.g. 0.032) */
  tremorStrength?: number;
  /** Optional external scale multiplier (if Framer Motion isn't owning transform) */
  applyTransform?: boolean;
}

/**
 * Lightweight 60fps Q-elastic tactile & cursor-tracking optical controller
 * for liquid-glass capsules and floating surfaces. Sleeps cleanly at idle.
 */
export function useLiquidJelly<T extends HTMLElement = HTMLDivElement>(
  options: LiquidJellyOptions = {}
) {
  const {
    maxTiltDeg = 4.5,
    pressSquish = 0.048,
    tremorStrength = 0.032,
    applyTransform = true,
  } = options;

  const elRef = useRef<T | null>(null);
  const rafRef = useRef<number>(0);
  const lastTimeRef = useRef<number>(0);
  const reducedMotionRef = useRef<boolean>(false);

  const stateRef = useRef<LiquidJellyState>({
    hover: 0,
    targetHover: 0,
    press: 0,
    targetPress: 0,
    stress: 0,
    jx: 50,
    jy: 24,
    targetJx: 50,
    targetJy: 24,
    px: 0,
    py: 0,
    targetPx: 0,
    targetPy: 0,
    scale: 1,
    vScale: 0,
    tremorAmp: 0,
    tremorPhase: 0,
    rotX: 0,
    rotY: 0,
    vRotX: 0,
    vRotY: 0,
    angleDeg: 135,
    running: false,
  });

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)');
    reducedMotionRef.current = mq.matches;
    const onChange = (e: MediaQueryListEvent) => {
      reducedMotionRef.current = e.matches;
    };
    mq.addEventListener?.('change', onChange);
    return () => {
      mq.removeEventListener?.('change', onChange);
      if (rafRef.current) cancelAnimationFrame(rafRef.current);
    };
  }, []);

  const step = useCallback(
    (now: number) => {
      const el = elRef.current;
      const s = stateRef.current;
      if (!el) {
        s.running = false;
        return;
      }

      const dtMs = lastTimeRef.current ? clamp(now - lastTimeRef.current, 4, 34) : 16.67;
      lastTimeRef.current = now;
      const dt = dtMs / 16.667;
      const reduced = reducedMotionRef.current;

      // Smooth cursor light & tilt targets
      const followRate = 1 - Math.pow(0.72, dt);
      s.hover += (s.targetHover - s.hover) * followRate;
      s.press += (s.targetPress - s.press) * (1 - Math.pow(0.62, dt));
      s.jx += (s.targetJx - s.jx) * followRate;
      s.jy += (s.targetJy - s.jy) * followRate;
      s.px += (s.targetPx - s.px) * followRate;
      s.py += (s.targetPy - s.py) * followRate;

      // Stress decays smoothly while rising on press & tremor
      const targetStress = clamp(
        s.press * 0.72 + s.tremorAmp * 14 + s.hover * 0.14,
        0,
        1
      );
      s.stress += (targetStress - s.stress) * (1 - Math.pow(0.76, dt));

      // Optical dispersion angle tracks cursor vector around center
      s.angleDeg = Math.atan2(s.jy - 50, s.jx - 50) * (180 / Math.PI) + 135;

      // Underdamped macro scale spring + high-frequency Q-elastic tremor
      const targetScale = s.targetPress > 0 ? 1 - pressSquish : s.targetHover > 0 ? 1.012 : 1;
      s.vScale += (targetScale - s.scale) * 0.28 * dt;
      s.vScale *= Math.pow(0.72, dt);
      s.scale = clamp(s.scale + s.vScale * dt, 0.88, 1.1);

      if (!reduced && s.tremorAmp > 0.0002) {
        s.tremorPhase += 0.92 * dt; // ~14Hz silky pudding micro-tremor
        s.tremorAmp *= Math.pow(0.84, dt);
      } else {
        s.tremorAmp = 0;
      }

      const tremorWave = reduced ? 0 : Math.sin(s.tremorPhase) * s.tremorAmp;
      const sx = s.scale + tremorWave;
      const sy = s.scale - tremorWave * 0.92;

      // 3D press/hover tilt spring
      const tiltBoost = s.targetPress > 0 ? 1.25 : 0.48;
      const targetRotX = reduced ? 0 : -s.py * maxTiltDeg * tiltBoost;
      const targetRotY = reduced ? 0 : s.px * maxTiltDeg * tiltBoost;

      s.vRotX += (targetRotX - s.rotX) * 0.25 * dt;
      s.vRotX *= Math.pow(0.74, dt);
      s.rotX += s.vRotX * dt;

      s.vRotY += (targetRotY - s.rotY) * 0.25 * dt;
      s.vRotY *= Math.pow(0.74, dt);
      s.rotY += s.vRotY * dt;

      // Write zero-rerender CSS optical properties
      el.style.setProperty('--jx', `${s.jx.toFixed(1)}%`);
      el.style.setProperty('--jy', `${s.jy.toFixed(1)}%`);
      el.style.setProperty('--j-hover', s.hover.toFixed(3));
      el.style.setProperty('--j-press', s.press.toFixed(3));
      el.style.setProperty('--j-stress', s.stress.toFixed(3));
      el.style.setProperty('--j-angle', `${s.angleDeg.toFixed(1)}deg`);
      el.style.setProperty('--j-px', s.px.toFixed(3));
      el.style.setProperty('--j-py', s.py.toFixed(3));

      if (applyTransform) {
        if (reduced) {
          el.style.transform = `scale(${s.scale.toFixed(4)})`;
        } else {
          el.style.transform = `perspective(760px) rotateX(${s.rotX.toFixed(2)}deg) rotateY(${s.rotY.toFixed(2)}deg) scale(${sx.toFixed(4)}, ${sy.toFixed(4)})`;
        }
      }

      // Sleep cleanly once settled
      const settled =
        s.targetHover === 0 &&
        s.targetPress === 0 &&
        s.hover < 0.005 &&
        s.press < 0.005 &&
        s.tremorAmp < 0.0003 &&
        Math.abs(s.scale - 1) < 0.0006 &&
        Math.abs(s.vScale) < 0.0006 &&
        Math.abs(s.rotX) < 0.02 &&
        Math.abs(s.rotY) < 0.02;

      if (settled) {
        s.hover = 0;
        s.press = 0;
        s.stress = 0;
        s.scale = 1;
        s.vScale = 0;
        s.rotX = 0;
        s.rotY = 0;
        s.tremorAmp = 0;
        s.running = false;
        lastTimeRef.current = 0;
        if (applyTransform) {
          el.style.transform = '';
        }
        return;
      }

      rafRef.current = requestAnimationFrame(step);
    },
    [applyTransform, maxTiltDeg, pressSquish]
  );

  const ensureLoop = useCallback(() => {
    const s = stateRef.current;
    if (!s.running) {
      s.running = true;
      lastTimeRef.current = performance.now();
      rafRef.current = requestAnimationFrame(step);
    }
  }, [step]);

  const updatePointerLocal = useCallback((clientX: number, clientY: number) => {
    const el = elRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    const nx = clamp((clientX - rect.left) / rect.width, 0, 1);
    const ny = clamp((clientY - rect.top) / rect.height, 0, 1);
    const s = stateRef.current;
    s.targetJx = nx * 100;
    s.targetJy = ny * 100;
    s.targetPx = nx * 2 - 1;
    s.targetPy = ny * 2 - 1;
  }, []);

  const onPointerEnter = useCallback(
    (e: ReactPointerEvent<T>) => {
      updatePointerLocal(e.clientX, e.clientY);
      stateRef.current.targetHover = 1;
      ensureLoop();
    },
    [ensureLoop, updatePointerLocal]
  );

  const onPointerMove = useCallback(
    (e: ReactPointerEvent<T>) => {
      updatePointerLocal(e.clientX, e.clientY);
      stateRef.current.targetHover = 1;
      ensureLoop();
    },
    [ensureLoop, updatePointerLocal]
  );

  const onPointerLeave = useCallback(() => {
    const s = stateRef.current;
    s.targetHover = 0;
    s.targetPress = 0;
    s.targetPx = 0;
    s.targetPy = 0;
    ensureLoop();
  }, [ensureLoop]);

  const onPointerDown = useCallback(
    (e: ReactPointerEvent<T>) => {
      updatePointerLocal(e.clientX, e.clientY);
      const s = stateRef.current;
      s.targetPress = 1;
      s.targetHover = 1;
      // Subtle initial compression thump
      s.vScale -= 0.018;
      ensureLoop();
    },
    [ensureLoop, updatePointerLocal]
  );

  const onPointerUp = useCallback(() => {
    const s = stateRef.current;
    if (s.targetPress > 0) {
      s.targetPress = 0;
      s.vScale += 0.042;
      s.tremorAmp = Math.max(s.tremorAmp, tremorStrength);
      s.tremorPhase = 0;
      ensureLoop();
    }
  }, [ensureLoop, tremorStrength]);

  const onPointerCancel = useCallback(() => {
    const s = stateRef.current;
    s.targetPress = 0;
    s.tremorAmp = Math.max(s.tremorAmp, tremorStrength * 0.65);
    ensureLoop();
  }, [ensureLoop, tremorStrength]);

  const triggerPulse = useCallback(
    (multiplier = 1) => {
      const s = stateRef.current;
      s.vScale += 0.036 * multiplier;
      s.tremorAmp = clamp(tremorStrength * multiplier, 0, 0.055);
      s.tremorPhase = 0;
      s.stress = clamp(s.stress + 0.55 * multiplier, 0, 1);
      ensureLoop();
    },
    [ensureLoop, tremorStrength]
  );

  const setRef = useCallback((node: T | null) => {
    elRef.current = node;
  }, []);

  const handlers = useMemo(
    () => ({
      onPointerEnter,
      onPointerMove,
      onPointerLeave,
      onPointerDown,
      onPointerUp,
      onPointerCancel,
    }),
    [
      onPointerCancel,
      onPointerDown,
      onPointerEnter,
      onPointerLeave,
      onPointerMove,
      onPointerUp,
    ]
  );

  return useMemo(
    () => ({
      ref: setRef,
      triggerPulse,
      handlers,
    }),
    [handlers, setRef, triggerPulse]
  );
}
