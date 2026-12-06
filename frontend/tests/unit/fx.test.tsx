import { readFileSync } from "node:fs";
import { join } from "node:path";

import { render, screen } from "@testing-library/react";
import { Inbox } from "lucide-react";
import { describe, expect, it } from "vitest";

import { EmptyState } from "@/components/empty-state";
import { AmbientBackdrop } from "@/components/fx/ambient-backdrop";
import { stagger } from "@/components/fx/stagger";
import { ResultBadge, SignalBadge, StateBadge } from "@/components/status";

const css = readFileSync(join(__dirname, "../../app/globals.css"), "utf8");

describe("fx foundations", () => {
  it("caps the stagger index so long lists settle quickly", () => {
    expect(stagger(2)).toEqual({ "--fx-i": 2 });
    expect(stagger(40)).toEqual({ "--fx-i": 10 });
  });

  it("keeps the ambient backdrop out of the accessibility tree", () => {
    const { container } = render(<AmbientBackdrop />);
    expect(container.firstElementChild).toHaveAttribute("aria-hidden", "true");
  });

  it("renders an empty state with a decorative illustration, title and one-line hint", () => {
    const { container } = render(<EmptyState icon={Inbox} title="No checks yet">Start one from the candidate list.</EmptyState>);
    expect(screen.getByRole("heading", { name: "No checks yet" })).toBeInTheDocument();
    expect(screen.getByText("Start one from the candidate list.")).toBeInTheDocument();
    expect(container.querySelector("[aria-hidden] svg")).not.toBeNull();
  });

  it("maps status colours: clear is emerald, review amber, failed and concerning rose", () => {
    render(
      <>
        <ResultBadge result="clear" />
        <ResultBadge result="review" />
        <StateBadge state="failed" />
        <SignalBadge signal="concerning" />
      </>,
    );
    expect(screen.getByText("Clear").className).toMatch(/text-success/);
    expect(screen.getByText("Review").className).toMatch(/text-amber/);
    expect(screen.getByText("Failed").className).toMatch(/text-destructive/);
    expect(screen.getByText("Signal concerning").className).toMatch(/text-destructive/);
  });

  it("turns every fx animation off under prefers-reduced-motion", () => {
    const block = css.slice(css.indexOf("@media (prefers-reduced-motion: reduce)"));
    for (const selector of [".fx-aurora", ".fx-page", ".fx-rise", ".fx-shimmer::after"]) {
      expect(block).toContain(selector);
    }
    expect(block).toContain("animation: none");
  });
});
