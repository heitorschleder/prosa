import { MARK_PATH, MARK_VIEWBOX } from "./mark";

/** The Prosa mark in the console. Decorative: the product name or a label always sits next to it. */
export function ProsaMark({ className }: { className?: string }) {
  return (
    <svg
      viewBox={MARK_VIEWBOX}
      className={className}
      aria-hidden="true"
      focusable="false"
      fill="none"
      stroke="currentColor"
      strokeWidth={2.25}
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d={MARK_PATH} />
    </svg>
  );
}
