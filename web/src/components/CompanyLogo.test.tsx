// The employer's mark: the logo image when allowed, otherwise (and after any error) initials.
import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";

import { LogoKeyProvider } from "@/hooks/useCompanyLogos";
import { queryKeys } from "@/lib/api";
import { createTestQueryClient, renderWithProviders, TestProviders } from "@/test/render";

import { CompanyLogo, CompanyLogoView } from "./CompanyLogo";

const SRC = "https://img.logo.dev/wellenreiter.de?token=pk_test_123&size=32";

/** The initials the mark draws (from an attribute, so they are not part of the text). */
function initialsOf(logo: HTMLElement): string | null {
  return logo.querySelector("[data-initials]")?.getAttribute("data-initials") ?? null;
}

function logoOf(container: HTMLElement): HTMLElement {
  return container.querySelector("[data-testid='company-logo']") as HTMLElement;
}

describe("CompanyLogoView", () => {
  it("shows the image over the initials, decorative when the name is next to it", () => {
    const { container } = renderWithProviders(
      <CompanyLogoView name="Wellenreiter Mode SE" src={SRC} />,
    );
    const logo = logoOf(container);
    const image = logo.querySelector("img") as HTMLImageElement;
    expect(logo).toHaveAttribute("aria-hidden", "true");
    expect(logo).toHaveAttribute("data-kind", "image");
    expect(image).toHaveAttribute("alt", "");
    expect(image).toHaveAttribute("referrerpolicy", "origin");
    expect(image).toHaveAttribute("loading", "lazy");
    expect(image).toHaveAttribute("decoding", "async");
    expect(image.getAttribute("src")).toBe(SRC);
    expect(initialsOf(logo)).toBe("WM"); // under the image until it has loaded
    expect(logo).not.toHaveAttribute("data-loaded");
    expect(logo.textContent).toBe(""); // the name next to it reads without the initials
    fireEvent.load(image);
    expect(logo).toHaveAttribute("data-loaded");
  });

  it("falls back to the initials on an error and never asks again", () => {
    const { container, rerender } = renderWithProviders(
      <CompanyLogoView name="Kontor Bank AG" src={SRC} />,
    );
    fireEvent.error(logoOf(container).querySelector("img") as HTMLImageElement);
    expect(logoOf(container).querySelector("img")).toBeNull();
    expect(logoOf(container)).toHaveAttribute("data-kind", "initials");
    expect(initialsOf(logoOf(container))).toBe("KB");
    rerender(<CompanyLogoView name="Kontor Bank AG" src={SRC} />);
    expect(logoOf(container).querySelector("img")).toBeNull(); // no retry loop
  });

  it("names the company when no name is written next to it", () => {
    renderWithProviders(<CompanyLogoView name="Tidewater Labs" src={SRC} nameShown={false} />);
    expect(screen.getByRole("img", { name: "Tidewater Labs logo" })).toBeInTheDocument();
    renderWithProviders(<CompanyLogoView name="Kranich Health" src={null} nameShown={false} />);
    expect(initialsOf(screen.getByRole("img", { name: "Kranich Health logo" }))).toBe("KH");
  });
});

function withLogos(
  key: string | null,
  status: { offline_mode: boolean } | undefined,
  display: { company_logos: boolean | null } | undefined,
) {
  const client = createTestQueryClient();
  if (status) client.setQueryData(queryKeys.authStatus, status);
  if (display) client.setQueryData(queryKeys.display, display);
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <TestProviders queryClient={client}>
        <LogoKeyProvider value={key}>{children}</LogoKeyProvider>
      </TestProviders>
    );
  };
}

describe("CompanyLogo", () => {
  const online = { offline_mode: false };

  it("loads the logo of the domain with the key, at the shown size", () => {
    const { container } = render(
      <CompanyLogo name="Wellenreiter" domain="wellenreiter.de" size={48} />,
      { wrapper: withLogos("pk_test_123", online, { company_logos: null }) },
    );
    const src = logoOf(container).querySelector("img")?.getAttribute("src") ?? "";
    expect(src).toMatch(/^https:\/\/img\.logo\.dev\/wellenreiter\.de\?/);
    expect(src).toContain("token=pk_test_123");
    expect(src).toContain("size=48");
    expect(src).toContain("fallback=404");
  });

  it.each([
    ["no key", null, online, { company_logos: null }, "wellenreiter.de"],
    [
      "offline mode",
      "pk_test_123",
      { offline_mode: true },
      { company_logos: null },
      "wellenreiter.de",
    ],
    ["the switch off", "pk_test_123", online, { company_logos: false }, "wellenreiter.de"],
    [
      "the mode still loading",
      "pk_test_123",
      undefined,
      { company_logos: true },
      "wellenreiter.de",
    ],
    ["no domain", "pk_test_123", online, { company_logos: true }, null],
    ["a domain that is not bare", "pk_test_123", online, { company_logos: true }, "x.com/a?b"],
  ] as const)(
    "shows initials and asks for nothing with %s",
    (_case, key, status, display, domain) => {
      const { container } = render(<CompanyLogo name="Wellenreiter Mode SE" domain={domain} />, {
        wrapper: withLogos(key, status, display),
      });
      expect(logoOf(container).querySelector("img")).toBeNull();
      expect(initialsOf(logoOf(container))).toBe("WM");
    },
  );
});
