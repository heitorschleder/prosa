import { Button, SandboxTag } from "@heitorschleder/trama";
import { useEffect, useMemo, useState } from "react";
import { ConsoleApi, loadSession, saveSession, type Session } from "./api";
import { Conversation } from "./Conversation";
import { Queue } from "./Queue";
import { SignIn } from "./SignIn";

function useHash(): string {
  const [hash, setHash] = useState(() => window.location.hash);
  useEffect(() => {
    const onChange = () => setHash(window.location.hash);
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return hash;
}

export function App() {
  const [session, setSession] = useState<Session | null>(() => loadSession());
  const hash = useHash();
  const signOut = () => {
    saveSession(null);
    setSession(null);
  };
  const api = useMemo(() => (session ? new ConsoleApi(session, undefined, signOut) : null), [session]);
  const conversationId = /^#\/c\/([0-9a-f-]{36})$/.exec(hash)?.[1];

  return (
    <>
      <header className="pc-header">
        <span className="pc-product">Prosa support console</span>
        <SandboxTag description="Sample data. Customers, orders and payments here are not real." />
        {session && (
          <span className="pc-session">
            <span className="tr-muted">Signed in as {session.operator}</span>
            <Button onClick={signOut}>Sign out</Button>
          </span>
        )}
      </header>
      <main className="pc-page">
        {!api ? (
          <SignIn
            onSignIn={(next) => {
              saveSession(next);
              setSession(next);
            }}
          />
        ) : conversationId ? (
          <Conversation key={conversationId} api={api} id={conversationId} />
        ) : (
          <Queue api={api} />
        )}
      </main>
    </>
  );
}
