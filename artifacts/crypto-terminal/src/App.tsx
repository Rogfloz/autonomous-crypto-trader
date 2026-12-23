import { useCallback, useEffect, useRef, useState } from "react";
import { ClerkProvider, SignIn, SignUp, Show, useClerk, useAuth, UserButton } from "@clerk/react";
import { publishableKeyFromHost } from "@clerk/react/internal";
import { Switch, Route, Redirect, Link, useLocation, Router as WouterRouter } from "wouter";
import { QueryClient, QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import { checkOwnerAccess } from "./access-check";

const queryClient = new QueryClient();

// REQUIRED — copy verbatim.
const clerkPubKey = publishableKeyFromHost(
  window.location.hostname,
  import.meta.env.VITE_CLERK_PUBLISHABLE_KEY,
);

// REQUIRED — copy verbatim. Empty in dev, auto-set in prod.
const clerkProxyUrl = import.meta.env.VITE_CLERK_PROXY_URL;

const basePath = import.meta.env.BASE_URL.replace(/\/$/, "");

function stripBase(path: string): string {
  return basePath && path.startsWith(basePath)
    ? path.slice(basePath.length) || "/"
    : path;
}

if (!clerkPubKey) {
  throw new Error("Missing VITE_CLERK_PUBLISHABLE_KEY in .env file");
}

const APP_NAME = "Autonomous Crypto Trader by AJS Innovation$";

const clerkAppearance = {
  cssLayerName: "clerk",
  options: {
    logoPlacement: "inside" as const,
    logoLinkUrl: basePath || "/",
    logoImageUrl: `${window.location.origin}${basePath}/favicon.svg`,
  },
  variables: {
    colorPrimary: "#3d7bf5",
    colorForeground: "#d9dee8",
    colorMutedForeground: "#8a93a6",
    colorDanger: "#ef5350",
    colorBackground: "#1a1f2e",
    colorInput: "#131722",
    colorInputForeground: "#d9dee8",
    colorNeutral: "#8a93a6",
    fontFamily: "'Space Grotesk', sans-serif",
    borderRadius: "6px",
  },
  elements: {
    rootBox: "w-full flex justify-center",
    cardBox: "bg-[#1a1f2e] border border-[#2a3142] rounded-lg w-[440px] max-w-full overflow-hidden",
    card: "!shadow-none !border-0 !bg-transparent !rounded-none",
    footer: "!shadow-none !border-0 !bg-transparent !rounded-none",
    headerTitle: "text-[#e6eaf2] font-semibold tracking-tight",
    headerSubtitle: "text-[#8a93a6]",
    socialButtonsBlockButtonText: "text-[#d9dee8]",
    formFieldLabel: "text-[#b4bccb] font-mono text-xs uppercase tracking-wider",
    footerActionLink: "text-[#5b93ff] hover:text-[#8ab0ff]",
    footerActionText: "text-[#8a93a6]",
    dividerText: "text-[#8a93a6]",
    identityPreviewEditButton: "text-[#5b93ff]",
    formFieldSuccessText: "text-[#26a69a]",
    alertText: "text-[#f3c1c0]",
    logoBox: "h-10",
    logoImage: "h-10",
    socialButtonsBlockButton: "bg-[#131722] border border-[#2a3142]",
    formButtonPrimary: "bg-[#3d7bf5] text-[#0d1018] font-semibold",
    formFieldInput: "bg-[#131722] border border-[#2a3142] text-[#d9dee8]",
    footerAction: "bg-transparent",
    dividerLine: "bg-[#2a3142]",
    alert: "bg-[#2a1719] border border-[#5a2a2c]",
    otpCodeFieldInput: "bg-[#131722] border border-[#2a3142] text-[#d9dee8]",
    formFieldRow: "gap-3",
    main: "gap-5",
  },
};

function Mark({ className = "" }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={className} aria-hidden>
      <rect width="32" height="32" rx="6" fill="#1e2433" />
      <path d="M5 22 L11 15 L16 19 L22 9 L27 13" fill="none" stroke="#3d7bf5" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="22" cy="9" r="2" fill="#26a69a" />
    </svg>
  );
}

function Wordmark() {
  return (
    <span className="flex items-center gap-2.5">
      <Mark className="h-7 w-7 shrink-0" />
      <span className="font-semibold tracking-tight text-sm sm:text-base">
        Autonomous Crypto Trader <span className="text-muted-foreground font-normal">by AJS Innovation$</span>
      </span>
    </span>
  );
}

function Home() {
  const facts = [
    ["Mode", "PAPER", "Simulated fills against live market data. Nothing is sent to an exchange."],
    ["Orders", "0 real", "No exchange API keys are used to place orders. No funds move."],
    ["Charges", "None", "Signing in costs nothing and never triggers a payment."],
    ["Access", "Owner only", "The terminal opens solely for the pre-approved owner account."],
  ];
  return (
    <div className="relative min-h-[100dvh] overflow-hidden">
      <div className="grid-bg pointer-events-none absolute inset-0" />
      <header className="relative z-10 mx-auto flex max-w-6xl items-center justify-between px-5 py-5">
        <Wordmark />
        <Link href="/sign-in" className="rounded-md border px-3.5 py-1.5 text-sm hover:bg-accent transition-colors">Owner sign in</Link>
      </header>
      <main className="relative z-10 mx-auto max-w-6xl px-5 pb-20 pt-14 md:pt-24">
        <div className="rise inline-flex items-center gap-2 rounded border border-[hsl(var(--up)/.4)] bg-[hsl(var(--up)/.08)] px-2.5 py-1 font-mono text-xs text-up">
          <span className="blink h-1.5 w-1.5 rounded-full bg-up" /> PAPER TRADING · NO REAL ORDERS
        </div>
        <h1 className="rise mt-6 max-w-4xl text-4xl font-semibold leading-[1.05] tracking-tight md:text-6xl" style={{ animationDelay: ".08s" }}>
          {APP_NAME}
        </h1>
        <p className="rise mt-6 max-w-2xl text-base text-muted-foreground md:text-lg" style={{ animationDelay: ".16s" }}>
          A private research terminal that watches crypto markets and runs its strategy on a simulated ledger.
          It is operated by one owner. Every trade it records is a paper trade — no exchange orders, no deposits, no charges.
        </p>
        <div className="rise mt-9 flex flex-wrap gap-3" style={{ animationDelay: ".24s" }}>
          <Link href="/sign-in" className="rounded-md bg-primary px-5 py-2.5 text-sm font-semibold text-primary-foreground hover:brightness-110 transition">Open terminal</Link>
          <a href="#how" className="rounded-md border px-5 py-2.5 text-sm hover:bg-accent transition-colors">How access works</a>
        </div>

        <section className="rise mt-20 grid overflow-hidden rounded-lg border sm:grid-cols-2 lg:grid-cols-4" style={{ animationDelay: ".32s" }}>
          {facts.map(([k, v, d], i) => (
            <div key={k} className={`bg-card/70 p-5 ${i ? "border-t sm:border-t-0 sm:border-l" : ""}`}>
              <div className="font-mono text-[11px] uppercase tracking-widest text-muted-foreground">{k}</div>
              <div className="mt-2 font-mono text-2xl text-foreground">{v}</div>
              <p className="mt-2 text-sm text-muted-foreground">{d}</p>
            </div>
          ))}
        </section>

        <section id="how" className="mt-20 grid gap-10 md:grid-cols-[1fr_1.4fr]">
          <h2 className="text-2xl font-semibold tracking-tight">How access works</h2>
          <ol className="space-y-5 font-mono text-sm">
            {[
              "Sign in with Clerk. Email must be verified.",
              "The server checks your verified email against its owner allowlist.",
              "Only an approved owner sees the live terminal. Everyone else is turned away with no account details shown.",
              "Access is re-checked every 30 seconds; if it lapses, the terminal closes.",
            ].map((s, i) => (
              <li key={i} className="flex gap-4 border-b pb-5 last:border-0">
                <span className="text-primary">0{i + 1}</span>
                <span className="text-foreground/85">{s}</span>
              </li>
            ))}
          </ol>
        </section>
      </main>
      <footer className="relative z-10 border-t px-5 py-6 text-center font-mono text-xs text-muted-foreground">
        Simulation only. Not financial advice. © AJS Innovation$
      </footer>
    </div>
  );
}

function AuthFrame({ children }: { children: React.ReactNode }) {
  return (
    <div className="relative flex min-h-[100dvh] flex-col items-center justify-center gap-6 bg-background px-4 py-10">
      <div className="grid-bg pointer-events-none absolute inset-0" />
      <Link href="/" className="relative z-10"><Wordmark /></Link>
      <div className="relative z-10 w-full">{children}</div>
      <p className="relative z-10 font-mono text-[11px] text-muted-foreground">PAPER TRADING · OWNER-ONLY ACCESS · NO CHARGES</p>
    </div>
  );
}

function SignInPage() {
  return (
    <AuthFrame>
      <SignIn routing="path" path={`${basePath}/sign-in`} signUpUrl={`${basePath}/sign-up`} />
    </AuthFrame>
  );
}

function SignUpPage() {
  return (
    <AuthFrame>
      <SignUp routing="path" path={`${basePath}/sign-up`} signInUrl={`${basePath}/sign-in`} />
    </AuthFrame>
  );
}

function LogoutButton() {
  const { signOut } = useClerk();
  return (
    <button type="button" onClick={() => signOut({ redirectUrl: basePath || "/" })}
      className="rounded border px-2.5 py-1 font-mono text-xs text-muted-foreground hover:bg-accent hover:text-foreground transition-colors">
      Log out
    </button>
  );
}

type GateState = "checking" | "ok" | "unauth" | "denied" | "setup" | "error";

function TerminalGate() {
  const { isLoaded, isSignedIn } = useAuth();
  const [state, setState] = useState<GateState>("checking");
  const pending = useRef(false);
  const generation = useRef(0);

  const check = useCallback(async () => {
    if (pending.current) return;
    pending.current = true;
    const request = ++generation.current;
    const result = await checkOwnerAccess(`${basePath}/auth/owner`);
    if (request === generation.current) {
      pending.current = false;
      setState(result);
    }
  }, []);

  useEffect(() => {
    if (!isLoaded || !isSignedIn) return;
    check();
    const id = window.setInterval(check, 30_000);
    const resume = () => { if (!document.hidden) void check(); };
    window.addEventListener("online", resume);
    window.addEventListener("focus", resume);
    document.addEventListener("visibilitychange", resume);
    return () => {
      generation.current++;
      pending.current = false;
      window.clearInterval(id);
      window.removeEventListener("online", resume);
      window.removeEventListener("focus", resume);
      document.removeEventListener("visibilitychange", resume);
    };
  }, [isLoaded, isSignedIn, check]);

  return (
    <div className="flex h-[100dvh] flex-col">
      <div className="flex h-10 shrink-0 items-center justify-between gap-3 border-b bg-card px-3">
        <span className="flex min-w-0 items-center gap-2">
          <Mark className="h-5 w-5 shrink-0" />
          <span className="truncate text-xs font-medium sm:text-sm">{APP_NAME}</span>
          <span className="hidden rounded bg-[hsl(var(--up)/.12)] px-1.5 py-0.5 font-mono text-[10px] text-up sm:inline">PAPER</span>
        </span>
        <span className="flex items-center gap-2.5">
          <UserButton />
          <LogoutButton />
        </span>
      </div>
      {state === "ok" ? (
        <iframe src="/terminal/" title="Trading terminal" className="w-full flex-1 border-0 bg-background" />
      ) : (
        <GateMessage state={state} onRetry={() => { setState("checking"); check(); }} />
      )}
    </div>
  );
}

function GateMessage({ state, onRetry }: { state: GateState; onRetry: () => void }) {
  if (state === "checking") {
    return (
      <div className="flex flex-1 flex-col gap-3 p-4">
        <div className="h-8 w-1/3 animate-pulse rounded bg-muted" />
        <div className="flex-1 animate-pulse rounded bg-muted/60" />
        <p className="font-mono text-xs text-muted-foreground">Verifying owner access…</p>
      </div>
    );
  }
  const copy: Record<string, [string, string]> = {
    unauth: ["Session expired", "Your sign-in is no longer valid. Retry, or log out and sign in again."],
    denied: ["Access denied", "This terminal is restricted to its owner. This account is not authorized."],
    setup: ["Access verification unavailable", "The server could not complete the owner check. It may be temporarily unavailable or need configuration. Retrying automatically."],
    error: ["Connection problem", "Could not reach or verify the terminal after three attempts. Reconnecting automatically when you return online. Your saved paper account has not been reset."],
  };
  const [title, body] = copy[state];
  return (
    <div className="flex flex-1 items-center justify-center p-6">
      <div className="max-w-md rounded-lg border bg-card p-7 text-center">
        <div className={`mx-auto mb-4 h-1 w-12 rounded ${state === "denied" ? "bg-down" : "bg-primary"}`} />
        <h2 className="text-xl font-semibold">{title}</h2>
        <p className="mt-2 text-sm text-muted-foreground">{body}</p>
        <div className="mt-6 flex justify-center gap-3">
          <button type="button" onClick={onRetry} className="rounded-md bg-primary px-4 py-2 text-sm font-semibold text-primary-foreground hover:brightness-110">Retry</button>
          <LogoutButton />
        </div>
      </div>
    </div>
  );
}

function HomeRedirect() {
  return (
    <>
      <Show when="signed-in"><Redirect to="/terminal-access" /></Show>
      <Show when="signed-out"><Home /></Show>
    </>
  );
}

function Portal() {
  return (
    <>
      <Show when="signed-in"><TerminalGate /></Show>
      <Show when="signed-out"><Redirect to="/" /></Show>
    </>
  );
}

function ClerkQueryClientCacheInvalidator() {
  const { addListener } = useClerk();
  const qc = useQueryClient();
  const prevUserIdRef = useRef<string | null | undefined>(undefined);
  useEffect(() => {
    const unsubscribe = addListener(({ user }) => {
      const userId = user?.id ?? null;
      if (prevUserIdRef.current !== undefined && prevUserIdRef.current !== userId) qc.clear();
      prevUserIdRef.current = userId;
    });
    return unsubscribe;
  }, [addListener, qc]);
  return null;
}

function ClerkProviderWithRoutes() {
  const [, setLocation] = useLocation();
  return (
    <ClerkProvider
      publishableKey={clerkPubKey}
      proxyUrl={clerkProxyUrl}
      appearance={clerkAppearance}
      signInUrl={`${basePath}/sign-in`}
      signUpUrl={`${basePath}/sign-up`}
      localization={{
        signIn: { start: { title: "Owner sign in", subtitle: "Paper-trading terminal · owner access only" } },
        signUp: { start: { title: "Create your account", subtitle: "Only the pre-approved owner can open the terminal" } },
      }}
      routerPush={(to) => setLocation(stripBase(to))}
      routerReplace={(to) => setLocation(stripBase(to), { replace: true })}
    >
      <QueryClientProvider client={queryClient}>
        <ClerkQueryClientCacheInvalidator />
        <Switch>
          <Route path="/" component={HomeRedirect} />
          <Route path="/sign-in/*?" component={SignInPage} />
          <Route path="/sign-up/*?" component={SignUpPage} />
          <Route path="/terminal-access" component={Portal} />
          <Route><Redirect to="/" /></Route>
        </Switch>
      </QueryClientProvider>
    </ClerkProvider>
  );
}

function App() {
  return (
    <WouterRouter base={basePath}>
      <ClerkProviderWithRoutes />
    </WouterRouter>
  );
}

export default App;
