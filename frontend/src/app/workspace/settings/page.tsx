import type { Metadata } from "next";

import { WorkspaceSettings } from "@/components/workspace/WorkspaceSettings";

export const metadata: Metadata = {
  title: "Workspace settings · Nitya Policy Docs",
};

export default function WorkspaceSettingsPage() {
  return <WorkspaceSettings />;
}
