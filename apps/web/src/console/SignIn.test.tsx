import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { fakeFetch } from "../../test/fakeFetch";
import { SignIn } from "./SignIn";

describe("SignIn", () => {
  it("checks the token before signing in", async () => {
    const fetchFn = fakeFetch({ "GET /handoffs": () => [401, { detail: "send Authorization" }] });
    const onSignIn = vi.fn();
    render(<SignIn onSignIn={onSignIn} fetchFn={fetchFn} />);
    await userEvent.type(screen.getByLabelText("Your name"), "Ana");
    await userEvent.type(screen.getByLabelText("Operator token"), "wrong");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The operator token was not accepted.");
    expect(onSignIn).not.toHaveBeenCalled();
  });

  it("signs in with a trimmed name", async () => {
    const fetchFn = fakeFetch({ "GET /handoffs": () => [200, { data: [] }] });
    const onSignIn = vi.fn();
    render(<SignIn onSignIn={onSignIn} fetchFn={fetchFn} />);
    await userEvent.type(screen.getByLabelText("Your name"), "  Ana ");
    await userEvent.type(screen.getByLabelText("Operator token"), "sandbox-operator-token");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await vi.waitFor(() => expect(onSignIn).toHaveBeenCalledWith({ operator: "Ana", token: "sandbox-operator-token" }));
  });
});
