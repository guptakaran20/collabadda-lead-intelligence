"use client";
import { createContext, useContext, useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";
import { animate, useReducedMotion } from "motion/react";

export const EASE = [0.22, 1, 0.36, 1] as const;

/** Intro timing handed from a Card to the charts inside it. */
export type Intro = { delay: number; ready: boolean; reduced: boolean };
const IntroCtx = createContext<Intro>({ delay: 0, ready: true, reduced: false });
export const IntroProvider = IntroCtx.Provider;
export const useIntro = () => useContext(IntroCtx);

/** Entry delay from on-screen position, so cards cascade top-left to bottom-right (~110ms per card). */
export function useEntryDelay(ref: RefObject<HTMLElement | null>) {
  const [delay, setDelay] = useState<number | null>(null);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return setDelay(0);
    const r = el.getBoundingClientRect();
    const y = Math.max(0, r.top - 70);
    const x = Math.max(0, r.left - 260);
    setDelay(Math.min(1.3, y * 0.0009 + x * 0.0003));
  }, [ref]);
  return delay;
}

export function useMotionOK() {
  return !useReducedMotion();
}

const int = (v: number) => Math.round(v).toLocaleString("en-US");

/** Counts up from 0 once when its card enters; later value changes tween briefly (no replay on polls). */
export function CountUp({ value, format = int, extraDelay = 0, duration = 1.2 }: {
  value: number; format?: (v: number) => string; extraDelay?: number; duration?: number;
}) {
  const ref = useRef<HTMLSpanElement>(null);
  const { delay, ready, reduced } = useIntro();
  const shown = useRef(0);
  const done = useRef(false);
  useEffect(() => {
    const el = ref.current;
    if (!el || !ready) return;
    if (reduced) {
      el.textContent = format(value);
      shown.current = value;
      done.current = true;
      return;
    }
    const first = !done.current;
    const c = animate(shown.current, value, {
      duration: first ? duration : 0.5,
      delay: first ? delay + extraDelay : 0,
      ease: EASE,
      onUpdate: (v) => {
        shown.current = v;
        el.textContent = format(v);
      },
      onComplete: () => {
        done.current = true;
      },
    });
    // Safety net: if frames are throttled (background tab, slow device), still land on the real value.
    const wait = ((first ? duration + delay + extraDelay : 0.5) + 0.6) * 1000;
    const t = setTimeout(() => {
      c.stop();
      shown.current = value;
      done.current = true;
      el.textContent = format(value);
    }, wait);
    return () => {
      clearTimeout(t);
      c.stop();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value, ready, reduced]);
  return <span ref={ref}>{format(reduced ? value : 0)}</span>;
}
