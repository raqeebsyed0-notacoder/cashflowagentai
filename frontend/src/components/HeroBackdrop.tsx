import { lazy, Suspense, useEffect, useRef, useState } from "react";

const VIDEO_SRC = `${import.meta.env?.BASE_URL || "/"}hero-loop.mp4`;

// The runtime is the heavy part: it stays a separate chunk that is only
// fetched once the hero is on screen and the device is a fine-pointer device.
const SplineScene = lazy(async () => {
  const module = await import("./SplineScene");
  return { default: module.SplineScene };
});

type Props = {
  posterSrc: string;
  className?: string;
};

/**
 * Chooses the hero backdrop once, after the first paint:
 *  - coarse pointer (touch device, no mouse) or reduced motion: a muted loop
 *    of the same scene, baked so the phone never runs the 3D runtime.
 *  - fine pointer: the live scene, with the mouse follow effect intact.
 * The poster is rendered in the meantime, so first paint never depends on
 * either path.
 */
export function HeroBackdrop({ posterSrc, className = "" }: Props) {
  const [mode, setMode] = useState<"poster" | "live" | "video">("poster");

  useEffect(() => {
    const coarse = window.matchMedia("(pointer: coarse)").matches;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    setMode(reduced || coarse ? "video" : "live");
  }, []);

  if (mode === "video") {
    return <HeroVideo posterSrc={posterSrc} className={className} />;
  }
  if (mode === "live") {
    return (
      <Suspense
        fallback={
          <img
            src={posterSrc}
            alt=""
            className="h-full w-full object-cover"
            draggable={false}
          />
        }
      >
        <SplineScene posterSrc={posterSrc} className={className} />
      </Suspense>
    );
  }
  return <img src={posterSrc} alt="" className={`h-full w-full object-cover ${className}`} draggable={false} />;
}

function HeroVideo({ posterSrc, className }: Props) {
  const hostRef = useRef<HTMLDivElement>(null);
  const videoRef = useRef<HTMLVideoElement>(null);

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    let observer: IntersectionObserver | null = null;

    const play = () => {
      video.muted = true;
      video.play().catch(() => {
        // Autoplay can be blocked; the poster stays and the user can start it
        // by scrolling back into view.
      });
    };

    observer = new IntersectionObserver(
      (entries) => {
        if (entries[0]?.isIntersecting) play();
        else video.pause();
      },
      { threshold: 0 },
    );
    if (hostRef.current) observer.observe(hostRef.current);

    // The hero is in view on arrival; start immediately so the poster is
    // replaced as soon as the first frame is decoded.
    play();

    return () => observer?.disconnect();
  }, []);

  return (
    <div ref={hostRef} className={`absolute inset-0 overflow-hidden ${className}`} aria-hidden="true">
      <video
        src={VIDEO_SRC}
        poster={posterSrc}
        muted
        loop
        playsInline
        autoPlay
        preload="auto"
        disablePictureInPicture
        className="h-full w-full object-cover"
      />
    </div>
  );
}

export default HeroBackdrop;