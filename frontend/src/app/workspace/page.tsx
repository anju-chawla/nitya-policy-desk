import type { Metadata } from "next";

import { WorkspaceHome } from "@/components/workspace/WorkspaceHome";

export const metadata: Metadata = { title: "Workspace · Nitya Policy Docs" };

export default function WorkspacePage() {
  return <WorkspaceHome />;
}
