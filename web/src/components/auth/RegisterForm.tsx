// What: the sign-up form (POST /api/v1/auth/register). Only offered while the server says
//       `registration_open`.
// Why: the password rule is checked here for a fast answer and again by the API, whose
//      per-field messages (`error.fields`) are shown under the inputs.

"use client";

import { Button, PasswordInput, TextInput } from "@mantine/core";
import { useForm } from "@mantine/form";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { ErrorAlert } from "@/components/ErrorAlert";
import { useAuthStatus, useSessionQuery } from "@/hooks/useSession";
import { api, unwrap } from "@/lib/api";
import { LOGIN_PATH } from "@/lib/routes";

import { AuthCard } from "./AuthCard";
import classes from "./auth.module.css";
import { useAuthSubmit } from "./useAuthSubmit";

// Same limits as app/api/security.py.
export const PASSWORD_MIN_CHARS = 10;
export const PASSWORD_MAX_CHARS = 200;

interface RegisterValues {
  display_name: string;
  email: string;
  password: string;
}

export interface RegisterFormProps {
  /** Where to go after signing up; already validated with `safeNextPath`. */
  next: string;
}

export function RegisterForm({ next }: RegisterFormProps) {
  const router = useRouter();
  const status = useAuthStatus();
  const session = useSessionQuery();

  const alreadySignedIn = session.isSuccess;
  useEffect(() => {
    if (alreadySignedIn) router.replace(next);
  }, [alreadySignedIn, next, router]);

  const form = useForm<RegisterValues>({
    mode: "uncontrolled",
    initialValues: { display_name: "", email: "", password: "" },
    validate: {
      email: (value) => (value.trim() ? null : "Enter your email address."),
      password: (value) =>
        value.length >= PASSWORD_MIN_CHARS && value.length <= PASSWORD_MAX_CHARS
          ? null
          : `Use a password of ${PASSWORD_MIN_CHARS} to ${PASSWORD_MAX_CHARS} characters.`,
    },
  });

  const register = useAuthSubmit<RegisterValues>(
    async (values) => unwrap(await api.POST("/api/v1/auth/register", { body: values })),
    {
      next,
      onFieldErrors: (fields) =>
        form.setErrors({
          display_name: fields.display_name,
          email: fields.email,
          password: fields.password,
        }),
    },
  );

  const signInLink = (
    <>
      Already have an account? <Link href={LOGIN_PATH}>Sign in</Link>
    </>
  );

  if (status.data && !status.data.registration_open) {
    return (
      <AuthCard
        title="Registration is closed"
        lead="This server doesn't accept new accounts. Ask its administrator to create one for you."
        footer={signInLink}
      >
        {null}
      </AuthCard>
    );
  }

  return (
    <AuthCard
      title="Create your account"
      lead="Everything you add stays in your account on this server."
      footer={signInLink}
    >
      <form
        className={classes.form}
        onSubmit={form.onSubmit((values) => register.mutate(values))}
        noValidate
        aria-label="Create your account"
      >
        {status.error ? (
          <ErrorAlert error={status.error} onRetry={() => void status.refetch()} />
        ) : null}
        {register.error && !register.error.hasFieldErrors ? (
          <ErrorAlert error={register.error} title="Couldn't create the account" />
        ) : null}
        <TextInput
          label="Your name"
          description="Optional. Shown in the app and used to sign your letters."
          name="display_name"
          autoComplete="name"
          maxLength={100}
          key={form.key("display_name")}
          {...form.getInputProps("display_name")}
        />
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
          description={`At least ${PASSWORD_MIN_CHARS} characters.`}
          name="password"
          autoComplete="new-password"
          required
          key={form.key("password")}
          {...form.getInputProps("password")}
        />
        <Button type="submit" loading={register.isPending} fullWidth mt="xs">
          Create account
        </Button>
      </form>
    </AuthCard>
  );
}
