import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { UtilizationTable } from "./UtilizationTable";
import type { InsightsRow } from "../types";

const ROWS: InsightsRow[] = [
  {
    host_id: 1,
    hostname: "alpha",
    category: null,
    group: null,
    tags: [],
    busy_pct: 80,
    occupancy_pct: 90,
    waste_pct: 10,
    online_pct: 100,
    users_uniq: 2,
    reboots: 0,
    top_user: "alice",
    top_user_session_sec: 3600,
  },
  {
    host_id: 2,
    hostname: "beta",
    category: null,
    group: null,
    tags: [],
    busy_pct: null,
    occupancy_pct: null,
    waste_pct: null,
    online_pct: 0,
    users_uniq: 0,
    reboots: 0,
    top_user: null,
    top_user_session_sec: 0,
  },
  {
    host_id: 3,
    hostname: "gamma",
    category: null,
    group: null,
    tags: [],
    busy_pct: 30,
    occupancy_pct: 35,
    waste_pct: 5,
    online_pct: 100,
    users_uniq: 1,
    reboots: 0,
    top_user: "bob",
    top_user_session_sec: 60,
  },
];

function r(rows = ROWS) {
  return render(
    <MemoryRouter>
      <UtilizationTable rows={rows} />
    </MemoryRouter>,
  );
}

test("default sort: busy_pct desc → alpha > gamma > beta(null)", () => {
  r();
  const order = screen.getAllByTestId(/^row-/).map((el) => el.getAttribute("data-testid"));
  expect(order).toEqual(["row-1", "row-3", "row-2"]);
});

test("clicking busy_pct toggles to asc, nulls still last", async () => {
  r();
  await userEvent.click(screen.getByTestId("col-busy_pct"));
  const order = screen.getAllByTestId(/^row-/).map((el) => el.getAttribute("data-testid"));
  // asc: gamma(30) → alpha(80) → beta(null)
  expect(order).toEqual(["row-3", "row-1", "row-2"]);
});

test("clicking hostname sorts asc by name", async () => {
  r();
  await userEvent.click(screen.getByTestId("col-hostname"));
  const order = screen.getAllByTestId(/^row-/).map((el) => el.getAttribute("data-testid"));
  expect(order).toEqual(["row-1", "row-2", "row-3"]);
});

test("null pct cells render as em-dash", () => {
  r();
  const cell = screen.getByTestId("cell-2-busy_pct");
  expect(cell).toHaveTextContent("—");
});

test("empty rows shows placeholder", () => {
  r([]);
  expect(screen.getByTestId("utilization-table")).toHaveTextContent("没有匹配的主机");
});
