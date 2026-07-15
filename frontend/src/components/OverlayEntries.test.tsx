import { render, screen } from "@testing-library/react";
import { OverlayEntries } from "./OverlayEntries";

describe("OverlayEntries", () => {
  it("renders entries in given order", () => {
    render(
      <OverlayEntries
        overlay={{
          marker: true,
          entries: [
            { start_ts: 100, end_ts: 200, label: "alice", detail: "projA · x" },
            { start_ts: 300, end_ts: 400, label: "bob", detail: "projB · y" },
          ],
        }}
      />,
    );
    expect(screen.getByTestId("overlay-entries")).toBeInTheDocument();
    const items = screen.getAllByTestId("overlay-entry");
    expect(items).toHaveLength(2);
    expect(items[0].textContent).toContain("alice");
    expect(items[1].textContent).toContain("bob");
  });

  it("renders label, detail, and time range for each entry", () => {
    render(
      <OverlayEntries
        overlay={{
          marker: true,
          entries: [
            { start_ts: 1735689600, end_ts: 1735693200, label: "alice", detail: "projA · x" },
          ],
        }}
      />,
    );
    const item = screen.getByTestId("overlay-entry");
    expect(item.textContent).toContain("alice");
    expect(item.textContent).toContain("projA · x");
    expect(item.textContent).toMatch(/\d{2}\/\d{2} \d{2}:\d{2}/);
  });

  it("renders nothing when empty or undefined", () => {
    const { container: c1 } = render(<OverlayEntries overlay={{ marker: false, entries: [] }} />);
    expect(c1.querySelector('[data-testid="overlay-entries"]')).toBeNull();
    const { container: c2 } = render(<OverlayEntries overlay={undefined} />);
    expect(c2.querySelector('[data-testid="overlay-entries"]')).toBeNull();
  });
});
