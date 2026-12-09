import type { Metadata } from "next";

import { AuthForm } from "@/components/session/AuthForm";

export const metadata: Metadata = { title: "Create account · Nitya Policy Docs" };

export default function RegisterPage() {
  return <AuthForm mode="register" />;
}
