import { formatMinor, Icon, StatusBadge, type IconComponent } from "@heitorschleder/trama";
import { BookOpen, CreditCard, Headset, Truck, Undo2, Wrench } from "lucide-react";
import type { ToolCallTrace } from "./api";

type Args = Record<string, unknown>;

const text = (args: Args, key: string): string | null => {
  const value = args[key];
  return typeof value === "string" && value.trim() ? value : null;
};

/** Each tool the assistant or the copilot can call, in the operator's words. */
const TOOLS: Record<
  string,
  { icon: IconComponent; label: string; detail: (args: Args) => string | null; success?: string }
> = {
  search_docs: { icon: BookOpen, label: "Searched the docs", detail: (a) => text(a, "query") },
  get_payment: { icon: CreditCard, label: "Looked up a payment", detail: (a) => text(a, "payment_id") },
  track_order: { icon: Truck, label: "Tracked an order", detail: (a) => text(a, "order_id") },
  track_my_order: { icon: Truck, label: "Looked up the customer's order", detail: (a) => text(a, "order_id") },
  propose_refund: {
    icon: Undo2,
    label: "Proposed a refund",
    // Nothing is refunded until the operator confirms, so its success is not "Done".
    success: "Proposed",
    detail: (a) => {
      const payment = text(a, "payment_id");
      const amount = typeof a.amount_minor === "number" ? formatMinor(a.amount_minor, "BRL") : null;
      return amount && payment ? `${amount} on ${payment}` : (payment ?? amount);
    },
  },
  handoff_to_human: { icon: Headset, label: "Handed over to a person", detail: (a) => text(a, "reason") },
};

/**
 * One tool call: what was looked up, with what, and whether it worked. The result shows only when it
 * is known (copilot history stored before results were reported has none).
 */
export function ToolCallCard({ call }: { call: ToolCallTrace }) {
  const tool = TOOLS[call.name];
  const detail = tool ? tool.detail(call.arguments) : null;
  return (
    <div className="pc-tool">
      <span className="pc-tool__icon">
        <Icon icon={tool?.icon ?? Wrench} />
      </span>
      <span className="pc-tool__body">
        <span className="pc-tool__label">{tool?.label ?? call.name}</span>
        {detail && <span className="pc-tool__detail">{detail}</span>}
      </span>
      {call.isError === true && <StatusBadge label="Failed" tone="danger" />}
      {call.isError === false &&
        (tool?.success ? (
          <StatusBadge label={tool.success} tone="neutral" />
        ) : (
          <StatusBadge label="Done" tone="success" />
        ))}
    </div>
  );
}
