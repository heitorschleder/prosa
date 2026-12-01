/**
 * Icons for the chat frame and the loader, which are plain DOM: lucide's vanilla build, the same
 * release as the lucide-react icons Trama and the console use. Size and stroke come from Trama's
 * .tr-icon classes (the loader sets its own, as the host page has no Trama).
 */
import { createElement, type IconNode } from "lucide";

export type FrameIconSize = "sm" | "md" | "lg";

/** A decorative icon: always put a text label or an accessible name next to it. */
export function icon(node: IconNode, size: FrameIconSize): SVGElement {
  const svg = createElement(node);
  svg.setAttribute("class", `tr-icon tr-icon--${size}`);
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  return svg;
}
