import { renderToString } from "react-dom/server";
import Landing from "./components/Landing";

/**
 * Server render of the front door for the first HTML response.
 *
 * The 3D layer is deliberately off here: it is a client-only lazy canvas
 * that mounts after hydration, so the server HTML is the full hero, both
 * CTAs and the disclaimers without waiting on a third-party scene.
 */
export function renderLandingHtml(): string {
  return renderToString(<Landing />);
}