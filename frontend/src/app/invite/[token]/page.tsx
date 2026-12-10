import type { Metadata } from "next";
import { Suspense } from "react";

import { InviteLanding } from "@/components/workspace/InviteLanding";

export const metadata: Metadata = { title: "Invitation · Nitya Policy Docs" };

type Params = Promise<{ token: string }>;

async function WithToken({ params }: { params: Params }) {
  const { token } = await params;
  return <InviteLanding token={token} />;
}

export default function InvitePage({ params }: { params: Params }) {
  return (
    <Suspense fallback={<p className="mx-auto px-6 py-24 text-zinc-500">Loading invite…</p>}>
      <WithToken params={params} />
    </Suspense>
  );
}
