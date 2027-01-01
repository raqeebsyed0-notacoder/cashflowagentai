import { Application } from "@splinetool/runtime";
import { useEffect, useRef, useState } from "react";

/**
 * The live Spline canvas.
 *
 * Three rules keep it off the critical path:
 * 1. It mounts only when the hero is in view, and never before the first paint.
 * 2. It renders at devicePixelRatio capped at 1.5 and asks for a frame at most
 *    30 times a second, so a 120 Hz screen does not turn this into a full rate
 *    draw loop.
 * 3. It stops rendering when the hero leaves the viewport or the tab is hidden
 *    and resumes on return.
 *
 * The runtime runs in manual rendering mode: nothing is drawn until this
 * component asks for a frame. The poster underneath stays visible until the
 * scene is ready, so the hero is never empty and never waits on the runtime.
 */
// Optional chaining keeps this module usable from the server bundle, which
// has no import.meta.env: the scene is never fetched there.
const SCENE_URL = `${import.meta.env?.BASE_URL || "/"}scene.splinecode`;
const DPR_CAP = 1.5;
const FRAME_MS = 1000 / 30;
const LOADING_TIMEOUT_MS = 10000;

type Props = {
  posterSrc: string;
  className?: string;
};

export function SplineScene({ posterSrc, className = "" }: Props) {
  const hostRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const appRef = useRef<Application | null>(null);
  const startedRef = useRef(false);
  const visibleRef = useRef(false);
  const lastFrameRef = useRef(0);
  const rafRef = useRef<number | null>(null);
  const settledRef = useRef(false);
  const [status, setStatus] = useState<"loading" | "ready" | "failed">("loading");
  const [isVisible, setIsVisible] = useState(true);

  useEffect(() => {
    let cancelled = false;
    let observer: IntersectionObserver | null = null;
    let resizeObserver: ResizeObserver | null = null;
    let timeout: number | undefined;

    const resize = () => {
      const canvas = canvasRef.current;
      const app = appRef.current;
      if (!canvas || !app) return;
      const dpr = Math.min(window.devicePixelRatio || 1, DPR_CAP);
      const rect = canvas.getBoundingClientRect();
      const width = Math.max(1, Math.round(rect.width * dpr));
      const height = Math.max(1, Math.round(rect.height * dpr));
      if (canvas.width === width && canvas.height === height) return;
      canvas.width = width;
      canvas.height = height;
      app.setSize(width, height);
      app.requestRender();
    };

    const loop = () => {
      rafRef.current = requestAnimationFrame(loop);
      if (cancelled) return;
      if (!visibleRef.current || document.hidden) return;
      const now = performance.now();
      if (now - lastFrameRef.current < FRAME_MS - 3) return;
      lastFrameRef.current = now;
      appRef.current?.requestRender();
    };

    const start = () => {
      if (startedRef.current || cancelled) return;
      const canvas = canvasRef.current;
      if (!canvas) return;
      startedRef.current = true;

      const app = new Application(canvas, {
        renderMode: "manual",
        renderer: "webgl",
        htmlContentMode: "sandbox",
      });
      appRef.current = app;

      // A scene that never reports back must not leave a dead canvas on
      // screen. The poster underneath is the fallback by design.
      timeout = window.setTimeout(() => {
        if (settledRef.current || appRef.current !== app) return;
        setStatus("failed");
        app.dispose();
        if (appRef.current === app) appRef.current = null;
      }, LOADING_TIMEOUT_MS);

      app
        .load(SCENE_URL)
        .then(() => {
          if (cancelled) return;
          settledRef.current = true;
          resize();
          setStatus("ready");
          if (visibleRef.current && !document.hidden) app.play();
          lastFrameRef.current = 0;
        })
        .catch(() => {
          if (cancelled) return;
          settledRef.current = true;
          setStatus("failed");
          app.dispose();
          if (appRef.current === app) appRef.current = null;
        });
    };

    const handleVisibility = () => {
      const app = appRef.current;
      if (!app) return;
      if (document.hidden) {
        app.stop();
      } else if (visibleRef.current) {
        app.play();
        lastFrameRef.current = 0;
      }
    };

    observer = new IntersectionObserver(
      (entries) => {
        const entry = entries[0];
        if (!entry) return;
        visibleRef.current = entry.isIntersecting;
        setIsVisible(entry.isIntersecting);
        if (entry.isIntersecting) {
          start();
          appRef.current?.play();
          lastFrameRef.current = 0;
        } else {
          appRef.current?.stop();
        }
      },
      { threshold: 0, rootMargin: "200px 0px" },
    );
    if (hostRef.current) observer.observe(hostRef.current);

    resizeObserver = new ResizeObserver(resize);
    if (hostRef.current) resizeObserver.observe(hostRef.current);

    document.addEventListener("visibilitychange", handleVisibility);
    rafRef.current = requestAnimationFrame(loop);

    return () => {
      cancelled = true;
      if (timeout) window.clearTimeout(timeout);
      observer?.disconnect();
      resizeObserver?.disconnect();
      document.removeEventListener("visibilitychange", handleVisibility);
      if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
      appRef.current?.dispose();
      appRef.current = null;
    };
  }, []);

  return (
    <div
      ref={hostRef}
      className={`absolute inset-0 ${className}`}
      aria-hidden="true"
      data-spline-visible={isVisible ? "true" : "false"}
      data-spline-status={status}
    >
      {/* Poster: the first paint. It stays under the canvas until the scene
          is ready and is the whole backdrop if the scene never loads. */}
      <img
        src={posterSrc}
        alt=""
        className="absolute inset-0 h-full w-full object-cover"
        draggable={false}
      />
      <canvas
        ref={canvasRef}
        className="absolute inset-0 h-full w-full"
        style={{ opacity: status === "ready" ? 1 : 0 }}
      />
    </div>
  );
}

export default SplineScene;