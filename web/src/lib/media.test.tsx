import { render, screen } from "@testing-library/react";
import { renderToString } from "react-dom/server";
import { afterEach, describe, expect, it } from "vitest";

import { useMatchMedia } from "./media";

function Probe() {
  return (
    <span data-testid="probe">{useMatchMedia("(min-width: 60em)", true) ? "wide" : "narrow"}</span>
  );
}

const original = window.matchMedia;
function screenIs(wide: boolean) {
  window.matchMedia = ((query: string) => ({
    ...original(query),
    matches: wide,
  })) as typeof window.matchMedia;
}

describe("useMatchMedia", () => {
  afterEach(() => {
    window.matchMedia = original;
  });

  it("renders the server value on the server, whatever the window says", () => {
    screenIs(false);
    // The bug it replaces: Mantine's hook answered false here, so the server drew the
    // narrow layout and a wide browser hydrated the wide one.
    expect(renderToString(<Probe />)).toContain("wide");
  });

  it("answers the real value in the browser", () => {
    screenIs(false);
    render(<Probe />);
    expect(screen.getByTestId("probe")).toHaveTextContent("narrow");
  });
});
