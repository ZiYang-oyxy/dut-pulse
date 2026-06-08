import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { TagEditor } from "./TagEditor";
import { addTag, loadHostTags, loadTagCatalog, setHostTags } from "../lib/localStore";

function createMemoryStorage(): Storage {
  const entries = new Map<string, string>();
  return {
    get length() {
      return entries.size;
    },
    clear() {
      entries.clear();
    },
    getItem(key: string) {
      return entries.get(key) ?? null;
    },
    key(index: number) {
      return Array.from(entries.keys())[index] ?? null;
    },
    removeItem(key: string) {
      entries.delete(key);
    },
    setItem(key: string, value: string) {
      entries.set(key, value);
    },
  };
}

beforeEach(() => {
  Object.defineProperty(window, "localStorage", {
    configurable: true,
    value: createMemoryStorage(),
  });
  window.localStorage.clear();
});

describe("TagEditor", () => {
  it("renders catalog tags and prechecks host bindings", () => {
    addTag("调试中");
    addTag("常用");
    addTag("备用");
    setHostTags(1, ["调试中"]);

    render(<TagEditor hostId={1} onClose={() => {}} />);

    expect(screen.getByLabelText("调试中")).toBeChecked();
    expect(screen.getByLabelText("常用")).not.toBeChecked();
  });

  it("writes host tags when toggling a checkbox", async () => {
    const user = userEvent.setup();
    addTag("a");

    render(<TagEditor hostId={5} onClose={() => {}} />);
    await user.click(screen.getByLabelText("a"));

    expect(loadHostTags()[5]).toEqual(["a"]);
  });

  it("adds and binds a new tag on Enter", async () => {
    const user = userEvent.setup();

    render(<TagEditor hostId={9} onClose={() => {}} />);
    await user.type(screen.getByRole("textbox", { name: "新建标签" }), "调试中{enter}");

    expect(loadTagCatalog()).toContain("调试中");
    expect(loadHostTags()[9]).toContain("调试中");
  });

  it("calls onClose on outside mouse down", () => {
    const onClose = vi.fn();

    render(
      <>
        <button type="button">outside</button>
        <TagEditor hostId={1} onClose={onClose} />
      </>,
    );
    fireEvent.mouseDown(screen.getByText("outside"));

    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("reflects external catalog changes", async () => {
    render(<TagEditor hostId={1} onClose={() => {}} />);

    addTag("later");

    expect(await screen.findByLabelText("later")).toBeInTheDocument();
  });

  it("reflects external host tag changes", async () => {
    addTag("later");

    render(<TagEditor hostId={7} onClose={() => {}} />);
    const checkbox = screen.getByLabelText("later");

    expect(checkbox).not.toBeChecked();
    setHostTags(7, ["later"]);
    expect(await screen.findByLabelText("later")).toBeChecked();
    setHostTags(7, []);
    expect(await screen.findByLabelText("later")).not.toBeChecked();
  });
});
