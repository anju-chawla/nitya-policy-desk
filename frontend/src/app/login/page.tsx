import type { Metadata } from "next";

import { AuthForm } from "@/components/session/AuthForm";

export const metadata: Metadata = { title: "Sign in · ai-ask-docs" };

export default function LoginPage() {
  return <AuthForm mode="login" />;
}
