import { useEffect, useRef, useState } from "react";

/**
 * Capture aid for the mobile video: renders the same scene full bleed and
 * records the canvas with captureStream at 30 fps, then POSTs the webm to the
 * local bake server. Reached only with ?bake=record and linked from nowhere.
 */
export function BakeRecorder() {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [state, setState] = useState("loading");

  useEffect(() => {
    let cancelled = false;
    let rec: MediaRecorder | null = null;

    (async () => {
      const { Application } = await import("@splinetool/runtime");
      const canvas = canvasRef.current;
      if (!canvas) return;

      const app = new Application(canvas, {
        renderMode: "manual",
        renderer: "webgl",
        htmlContentMode: "sandbox",
      });

      const resize = () => {
        const width = Math.max(1, Math.round(canvas.clientWidth));
        const height = Math.max(1, Math.round(canvas.clientHeight));
        if (canvas.width === width && canvas.height === height) return;
        canvas.width = width;
        canvas.height = height;
        app.setSize(width, height);
        app.requestRender();
      };

      resize();
      const observer = new ResizeObserver(resize);
      observer.observe(canvas);

      let last = 0;
      const loop = () => {
        requestAnimationFrame(loop);
        const now = performance.now();
        if (now - last < 1000 / 30 - 3) return;
        last = now;
        app.requestRender();
      };

      try {
        await app.load("/scene.splinecode");
      } catch {
        if (!cancelled) setState("failed");
        return;
      }
      if (cancelled) return;
      resize();
      app.play();

      const stream = canvas.captureStream(30);
      const candidates = [
        "video/webm;codecs=vp9",
        "video/webm;codecs=vp8",
        "video/webm",
      ];
      const mimeType = candidates.find((type) => MediaRecorder.isTypeSupported(type));
      if (!mimeType) {
        if (!cancelled) setState("failed");
        return;
      }
      rec = new MediaRecorder(stream, { mimeType, videoBitsPerSecond: 8_000_000 });
      const chunks: BlobPart[] = [];
      rec.ondataavailable = (event) => {
        if (event.data.size > 0) chunks.push(event.data);
      };
      rec.onstop = async () => {
        const blob = new Blob(chunks, { type: "video/webm" });
        await fetch("/__collect/webm", { method: "POST", body: blob });
        if (!cancelled) setState("done");
      };
      rec.start(1000);
      if (!cancelled) setState("recording");

      window.setTimeout(() => rec?.stop(), 7000);
      loop();
    })();

    return () => {
      cancelled = true;
      rec?.stop();
    };
  }, []);

  return (
    <div>
      <canvas ref={canvasRef} style={{ display: "block", width: "100vw", height: "100vh" }} />
      <div style={{ position: "fixed", left: 0, bottom: 0, color: "white", font: "12px sans-serif" }}>
        {state}
      </div>
    </div>
  );
}