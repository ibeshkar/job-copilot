import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api, queryKeys, type AuthStatus, type UserOut } from "@/lib/api";
import { useUser } from "@/hooks/useSession";
import { apiError, okResult } from "@/test/fixtures";
import { createTestQueryClient, renderWithProviders } from "@/test/render";

import { AuthGuard } from "./AuthGuard";
import { LoginForm } from "./LoginForm";
import { RegisterForm } from "./RegisterForm";

const router = { replace: vi.fn(), push: vi.fn(), refresh: vi.fn() };
vi.mock("next/navigation", () => ({
  useRouter: () => router,
  usePathname: () => "/login",
}));

const USER: UserOut = { id: 7, email: "ada@example.com", display_name: "Ada Lovelace" };

type Handler = (init?: { body?: unknown }) => unknown;

/** Routes the client's GET/POST by path. A handler returns data or throws an ApiError. */
function serve(routes: Record<string, Handler>) {
  const calls: Array<{ method: string; path: string; body?: unknown }> = [];
  const answer = (method: string) => async (path: string, init?: { body?: unknown }) => {
    calls.push({ method, path, body: init?.body });
    const handler = routes[`${method} ${path}`];
    if (!handler) throw apiError(404);
    return okResult(await handler(init));
  };
  (
    vi.spyOn(api, "GET") as unknown as { mockImplementation: (fn: unknown) => void }
  ).mockImplementation(answer("GET"));
  (
    vi.spyOn(api, "POST") as unknown as { mockImplementation: (fn: unknown) => void }
  ).mockImplementation(answer("POST"));
  return calls;
}

const status =
  (overrides: Partial<AuthStatus> = {}): Handler =>
  () => ({
    registration_open: true,
    offline_mode: false,
    ...overrides,
  });
const signedOut: Handler = () => {
  throw apiError(401, { code: "not_authenticated", message: "Please sign in." });
};

beforeEach(() => {
  router.replace.mockClear();
});

describe("LoginForm", () => {
  it("signs in and goes to the page that was asked for", async () => {
    const calls = serve({
      "GET /api/v1/auth/status": status(),
      "GET /api/v1/auth/me": signedOut,
      "POST /api/v1/auth/login": () => USER,
    });
    const queryClient = createTestQueryClient();
    renderWithProviders(<LoginForm next="/jobs/3?tab=fit" />, { queryClient });

    await userEvent.type(screen.getByLabelText(/Email/), "ada@example.com");
    await userEvent.type(screen.getByLabelText(/Password/), "correct horse battery");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/jobs/3?tab=fit"));
    expect(calls.find((call) => call.method === "POST")?.body).toEqual({
      email: "ada@example.com",
      password: "correct horse battery",
    });
    // The signed-in user is known at once: the board does not ask again.
    expect(queryClient.getQueryData(queryKeys.me)).toEqual(USER);
  });

  it("shows one generic message for wrong credentials and stays on the page", async () => {
    serve({
      "GET /api/v1/auth/status": status(),
      "GET /api/v1/auth/me": signedOut,
      "POST /api/v1/auth/login": () => {
        throw apiError(401, {
          code: "invalid_credentials",
          message: "Email or password is incorrect.",
        });
      },
    });
    renderWithProviders(<LoginForm next="/board" />);
    await userEvent.type(screen.getByLabelText(/Email/), "ada@example.com");
    await userEvent.type(screen.getByLabelText(/Password/), "wrong");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Email or password is incorrect.");
    expect(router.replace).not.toHaveBeenCalled();
  });

  it("puts field errors from the API under the matching input", async () => {
    serve({
      "GET /api/v1/auth/status": status(),
      "GET /api/v1/auth/me": signedOut,
      "POST /api/v1/auth/login": () => {
        throw apiError(422, {
          code: "invalid_input",
          message: "Please check the form.",
          fields: { email: "Enter a valid email address." },
        });
      },
    });
    renderWithProviders(<LoginForm next="/board" />);
    await userEvent.type(screen.getByLabelText(/Email/), "not-an-email");
    await userEvent.type(screen.getByLabelText(/Password/), "x");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));

    const email = screen.getByLabelText(/Email/);
    await waitFor(() => expect(email).toHaveAttribute("aria-invalid", "true"));
    expect(screen.getByText("Enter a valid email address.")).toBeInTheDocument();
  });

  it("checks required fields before calling the API", async () => {
    const calls = serve({ "GET /api/v1/auth/status": status(), "GET /api/v1/auth/me": signedOut });
    renderWithProviders(<LoginForm next="/board" />);
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Enter your email address.")).toBeInTheDocument();
    expect(calls.some((call) => call.method === "POST")).toBe(false);
  });

  it("offers registration only while the server accepts new accounts", async () => {
    serve({
      "GET /api/v1/auth/status": status({ registration_open: false }),
      "GET /api/v1/auth/me": signedOut,
    });
    renderWithProviders(<LoginForm next="/board" />);
    expect(await screen.findByText(/New accounts are closed/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Create an account" })).toBeNull();
  });

  it("sends someone who is already signed in straight on", async () => {
    serve({ "GET /api/v1/auth/status": status(), "GET /api/v1/auth/me": () => USER });
    renderWithProviders(<LoginForm next="/cv" />);
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/cv"));
  });
});

describe("RegisterForm", () => {
  it("creates the account and goes on", async () => {
    const calls = serve({
      "GET /api/v1/auth/status": status(),
      "GET /api/v1/auth/me": signedOut,
      "POST /api/v1/auth/register": () => USER,
    });
    renderWithProviders(<RegisterForm next="/board" />);
    await userEvent.type(screen.getByLabelText(/Your name/), "Ada Lovelace");
    await userEvent.type(screen.getByLabelText(/Email/), "ada@example.com");
    await userEvent.type(screen.getByLabelText(/Password/), "correct horse battery");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/board"));
    expect(calls.find((call) => call.method === "POST")?.body).toEqual({
      display_name: "Ada Lovelace",
      email: "ada@example.com",
      password: "correct horse battery",
    });
  });

  it("refuses a short password before calling the API", async () => {
    const calls = serve({ "GET /api/v1/auth/status": status(), "GET /api/v1/auth/me": signedOut });
    renderWithProviders(<RegisterForm next="/board" />);
    await userEvent.type(screen.getByLabelText(/Email/), "ada@example.com");
    await userEvent.type(screen.getByLabelText(/Password/), "short");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText(/Use a password of 10 to 200 characters/)).toBeInTheDocument();
    expect(calls.some((call) => call.method === "POST")).toBe(false);
  });

  it("shows no form when registration is closed", async () => {
    serve({
      "GET /api/v1/auth/status": status({ registration_open: false }),
      "GET /api/v1/auth/me": signedOut,
    });
    renderWithProviders(<RegisterForm next="/board" />);
    expect(
      await screen.findByRole("heading", { name: "Registration is closed" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create account" })).toBeNull();
  });
});

describe("AuthGuard", () => {
  function Greeting() {
    return <p>Hello {useUser().display_name}</p>;
  }

  it("renders the app only once the session is confirmed", async () => {
    serve({ "GET /api/v1/auth/me": () => USER });
    renderWithProviders(
      <AuthGuard>
        <Greeting />
      </AuthGuard>,
    );
    expect(screen.getByRole("status")).toHaveTextContent("Checking your session");
    expect(screen.queryByText(/Hello/)).toBeNull();
    expect(await screen.findByText("Hello Ada Lovelace")).toBeInTheDocument();
  });

  it("shows nothing of the app to a signed-out visitor", async () => {
    serve({ "GET /api/v1/auth/me": signedOut });
    renderWithProviders(
      <AuthGuard>
        <Greeting />
      </AuthGuard>,
    );
    expect(await screen.findByText("Taking you to sign in…")).toBeInTheDocument();
    expect(screen.queryByText(/Hello/)).toBeNull();
  });

  it("offers Retry instead of bouncing to sign-in when the server is down", async () => {
    serve({
      "GET /api/v1/auth/me": () => {
        throw apiError(502, { code: "api_unreachable", message: "The server can't be reached." });
      },
    });
    renderWithProviders(
      <AuthGuard>
        <Greeting />
      </AuthGuard>,
    );
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The server can't be reached.");
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(screen.queryByText(/Hello/)).toBeNull();
  });
});
