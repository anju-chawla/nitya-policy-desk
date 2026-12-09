import { HealthStatus } from "@/components/HealthStatus";
import { LandingActions } from "@/components/session/LandingActions";

const APP_NAME = process.env.NEXT_PUBLIC_APP_NAME ?? "Nitya Policy Docs";

export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col justify-center gap-6 px-6 py-24">
      <h1 className="text-4xl font-semibold tracking-tight">{APP_NAME}</h1>
      <p className="text-lg text-zinc-600">
        Ask your documents a question. Get a streamed answer that cites the exact file and page.
      </p>
      <LandingActions />
      <div className="rounded-lg border border-zinc-200 bg-white p-4 shadow-sm">
        <HealthStatus />
      </div>
      <p className="text-sm text-zinc-400">Phase 1 · accounts and workspaces</p>
    </main>
  );
}
