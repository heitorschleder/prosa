import { Button, Field, Icon, Input, Notice } from "@heitorschleder/trama";
import { LogIn } from "lucide-react";
import { useState, type FormEvent } from "react";
import { ProsaMark } from "../brand/ProsaMark";
import { ApiError, ConsoleApi, type Session } from "./api";

export function SignIn({
  onSignIn,
  fetchFn,
}: {
  onSignIn: (session: Session) => void;
  fetchFn?: typeof fetch;
}) {
  const [operator, setOperator] = useState("");
  const [token, setToken] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const session = { operator: operator.trim(), token: token.trim() };
    if (!session.operator || !session.token) {
      setError("Enter your name and the operator token.");
      return;
    }
    setChecking(true);
    setError(null);
    try {
      await new ConsoleApi(session, fetchFn).verify();
      onSignIn(session);
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 401 ? "The operator token was not accepted." : String((err as Error).message),
      );
    } finally {
      setChecking(false);
    }
  };

  return (
    <section className="tr-stack pc-signin" aria-labelledby="signin-title">
      <span className="pc-logo pc-logo--lg">
        <ProsaMark className="pc-mark" />
      </span>
      <h1 id="signin-title">Sign in to the support console</h1>
      <p className="tr-muted">
        Sandbox: operators share one token, and names are not verified. Your name is shown to the customer when you
        reply.
      </p>
      {error && <Notice tone="error">{error}</Notice>}
      <form onSubmit={submit} className="tr-stack">
        <Field id="operator" label="Your name" hint="Shown to the customer, e.g. Ana.">
          {(control) => (
            <Input {...control} value={operator} maxLength={60} autoComplete="name" onChange={(e) => setOperator(e.target.value)} />
          )}
        </Field>
        <Field id="token" label="Operator token" hint="OPERATOR_TOKEN of the agent service.">
          {(control) => (
            <Input {...control} type="password" value={token} autoComplete="off" onChange={(e) => setToken(e.target.value)} />
          )}
        </Field>
        <div>
          <Button type="submit" variant="primary" disabled={checking}>
            <Icon icon={LogIn} />
            {checking ? "Checking…" : "Sign in"}
          </Button>
        </div>
      </form>
    </section>
  );
}
