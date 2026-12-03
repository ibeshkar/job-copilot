import type { Metadata } from "next";

import { RegisterForm } from "@/components/auth/RegisterForm";
import { safeNextPath } from "@/lib/routes";

export const metadata: Metadata = { title: "Create your account" };

type SearchParams = Promise<{ next?: string | string[] }>;

export default async function RegisterPage({ searchParams }: { searchParams: SearchParams }) {
  const { next } = await searchParams;
  return <RegisterForm next={safeNextPath(Array.isArray(next) ? next[0] : next)} />;
}
