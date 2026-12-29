import { Component, useEffect, useRef, useState, type ReactNode } from "react";
import Spline from "@splinetool/react-spline";

/**
 * The Spline scene is a third-party canvas. When it cannot load (offline,
 * blocked, slow) the page must still be a complete hero: the #0a0a0a base
 * plus the grid and the vignette carry it. This component never blocks the
 * copy or the CTAs on the 3D layer.
 */
const SCENE_URL =
  "https://prod.spline.design/TAjF5cL6QvD7TgZs/scene.splinecode";
const LOAD_TIMEOUT_MS = 15000;

type SceneState = "loading" | "ready" | "failed";

class SplineErrorBoundary extends Component<
  { children: ReactNode; failed: boolean },
  { hasError: boolean }
> {
  constructor(props: { children: ReactNode; failed: boolean }) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  componentDidCatch() {
    // The base layer is the fallback by design. Do not rethrow.
  }

  render() {
    if (this.props.failed || this.state.hasError) return null;
    return this.props.children;
  }
}

export function SplineScene() {
  const [state, setState] = useState<SceneState>("loading");
  const hostRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;

    const markFailed = () => setState("failed");
    host.addEventListener("error", markFailed, true);

    const timer = window.setTimeout(() => {
      // A scene that never reports a load must not leave a dead canvas on
      // screen. The hero stays fully readable on the base layer.
      setState((current) => (current === "loading" ? "failed" : current));
    }, LOAD_TIMEOUT_MS);

    return () => {
      host.removeEventListener("error", markFailed, true);
      window.clearTimeout(timer);
    };
  }, []);

  return (
    <div
      ref={hostRef}
      aria-hidden="true"
      className="absolute inset-0"
    >
      <SplineErrorBoundary failed={state === "failed"}>
        <Spline
          scene={SCENE_URL}
          className="h-full w-full"
          htmlContentMode="sandbox"
          onLoad={() => setState("ready")}
        />
      </SplineErrorBoundary>
    </div>
  );
}