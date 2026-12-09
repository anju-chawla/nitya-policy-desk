import type { Metadata } from "next";

import { AuthForm } from "@/components/session/AuthForm";

export const metadata: Metadata = { title: "Sign in · Nitya Policy Docs" };

export default function LoginPage() {
  return <AuthForm mode="login" />;
}
