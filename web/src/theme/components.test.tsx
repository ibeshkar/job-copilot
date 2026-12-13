// What: the theme's component defaults reach the rendered controls: 48 px controls by default,
//       40 px compact ones, and the shared focus class on Mantine controls.
// Used by: vitest.

import { Button, Select, TextInput } from "@mantine/core";
import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { renderWithProviders } from "@/test/render";

function styleOf(element: HTMLElement | null, name: string): string {
  let node: HTMLElement | null = element;
  while (node) {
    const value = node.style.getPropertyValue(name);
    if (value) return value;
    node = node.parentElement;
  }
  return "";
}

describe("theme component defaults", () => {
  it("makes buttons 48 px by default and 40 px when compact", () => {
    renderWithProviders(
      <>
        <Button>Default</Button>
        <Button size="sm">Compact</Button>
      </>,
    );
    expect(styleOf(screen.getByRole("button", { name: "Default" }), "--button-height")).toBe(
      "calc(3rem * var(--mantine-scale))",
    );
    expect(styleOf(screen.getByRole("button", { name: "Compact" }), "--button-height")).toBe(
      "calc(2.5rem * var(--mantine-scale))",
    );
  });

  it("makes text inputs and selects 48 px by default and 40 px when compact", () => {
    renderWithProviders(
      <>
        <TextInput label="Job title" />
        <TextInput label="Compact field" size="sm" />
        <Select label="Stage" data={["Saved", "Applied"]} />
      </>,
    );
    expect(styleOf(screen.getByLabelText("Job title"), "--input-height")).toBe(
      "calc(3rem * var(--mantine-scale))",
    );
    expect(styleOf(screen.getByLabelText("Compact field"), "--input-height")).toBe(
      "calc(2.5rem * var(--mantine-scale))",
    );
    expect(styleOf(screen.getAllByLabelText("Stage")[0] ?? null, "--input-height")).toBe(
      "calc(3rem * var(--mantine-scale))",
    );
  });

  it("gives Mantine controls the shared focus ring class", () => {
    renderWithProviders(<Button>Focus me</Button>);
    expect(screen.getByRole("button", { name: "Focus me" }).className).toMatch(/focus/);
  });
});
