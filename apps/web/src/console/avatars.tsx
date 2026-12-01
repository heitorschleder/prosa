import { Icon } from "@heitorschleder/trama";
import { UserRound } from "lucide-react";
import { ProsaMark } from "../brand/ProsaMark";

/*
 * Avatars for the two parties without initials. Customers are anonymous (the widget asks for no
 * name), so they get a person icon; the assistant gets the Prosa mark. Both are decorative: the
 * author's name is written next to them. Operators use Trama's Avatar with their initials.
 */

export function CustomerAvatar({ size = "md" }: { size?: "sm" | "md" }) {
  return (
    <span className={`tr-avatar tr-avatar--${size} pc-avatar--customer`} aria-hidden="true">
      <Icon icon={UserRound} size={size === "sm" ? "sm" : "md"} />
    </span>
  );
}

export function AssistantAvatar({ size = "md" }: { size?: "sm" | "md" }) {
  return (
    <span className={`tr-avatar tr-avatar--${size} pc-avatar--assistant`} aria-hidden="true">
      <ProsaMark className="pc-mark" />
    </span>
  );
}
