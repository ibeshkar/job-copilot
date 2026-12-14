// What: the sign-in form (POST /api/v1/auth/login).
// Why: field problems reported by the API (`error.fields`) appear under the matching input;
//      wrong credentials show one generic message that does not say which half was wrong.
//      After signing in the visitor lands on the page they originally asked for (`next`).

"use client";

import { Button, PasswordInput, TextInput } from "@mantine/core";
import { isNotEmpty, useForm } from "@mantine/form";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { ErrorAlert } from "@/components/ErrorAlert";
import { useAuthStatus, useSessionQuery } from "@/hooks/useSession";
import { api, unwrap } from "@/lib/api";
import { HOME_PATH, REGISTER_PATH } from "@/lib/routes";

import { AuthCard } from "./AuthCard";
import classes from "./auth.module.css";
import { useAuthSubmit } from "./useAuthSubmit";

interface LoginValues {
  email: string;
  password: string;
}

export interface LoginFormProps {
  /** Where to go after signing in; already validated with `safeNextPath`. */
  next: string;
}

export function LoginForm({ next }: LoginFormProps) {
  const router = useRouter();
  const status = useAuthStatus();
  const session = useSessionQuery();

  // Someone who is already signed in has nothing to do here.
  const alreadySignedIn = session.isSuccess;
  useEffect(() => {
    if (alreadySignedIn) router.replace(next);
  }, [alreadySignedIn, next, router]);

  const form = useForm<LoginValues>({
    mode: "uncontrolled",
    initialValues: { email: "", password: "" },
    validate: {
      email: isNotEmpty("Enter your email address."),
      password: isNotEmpty("Enter your password."),
    },
  });

  const login = useAuthSubmit<LoginValues>(
    async (values) => unwrap(await api.POST("/api/v1/auth/login", { body: values })),
    {
      next,
      onFieldErrors: (fields) => form.setErrors({ email: fields.email, password: fields.password }),
    },
  );

  const registerHref =
    next === HOME_PATH ? REGISTER_PATH : `${REGISTER_PATH}?next=${encodeURIComponent(next)}`;

  return (
    <AuthCard
      title="Sign in"
      lead="Your applications, documents and drafts are private to your account."
      footer={
        status.data?.registration_open ? (
          <>
            New here? <Link href={registerHref}>Create an account</Link>
          </>
        ) : status.data ? (
          "New accounts are closed on this server. Ask its administrator for one."
        ) : null
      }
    >
      <form
        className={classes.form}
        onSubmit={form.onSubmit((values) => login.mutate(values))}
        noValidate
        aria-label="Sign in"
      >
        {login.error && !login.error.hasFieldErrors ? (
          <ErrorAlert error={login.error} title="Couldn't sign you in" />
        ) : null}
        <TextInput
          label="Email"
          type="email"
          name="email"
          autoComplete="username"
          inputMode="email"
          autoCapitalize="none"
          spellCheck={false}
          required
          key={form.key("email")}
          {...form.getInputProps("email")}
        />
        <PasswordInput
          label="Password"
          name="password"
          autoComplete="current-password"
          required
          key={form.key("password")}
          {...form.getInputProps("password")}
        />
        <Button type="submit" loading={login.isPending} fullWidth mt="xs">
          Sign in
        </Button>
      </form>
    </AuthCard>
  );
}
