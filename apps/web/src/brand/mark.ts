/**
 * The Prosa mark: a "P" monogram whose bowl closes with a short diagonal back into the stem. Drawn
 * as an outline on a 24 px grid with round caps, like the lucide icons it sits next to; shown white
 * on the wine accent (assistant avatar, console logo).
 */
export const MARK_VIEWBOX = "0 0 24 24";
export const MARK_PATH = "M7 21V4h6a5.5 5.5 0 0 1 0 11h-2.5L7 18";

const SVG_NS = "http://www.w3.org/2000/svg";

/** The mark as a DOM node for the vanilla chat frame; decorative, so a label must sit next to it. */
export function markSvg(className: string): SVGSVGElement {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", MARK_VIEWBOX);
  svg.setAttribute("class", className);
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "2.25");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  const path = document.createElementNS(SVG_NS, "path");
  path.setAttribute("d", MARK_PATH);
  svg.append(path);
  return svg;
}
