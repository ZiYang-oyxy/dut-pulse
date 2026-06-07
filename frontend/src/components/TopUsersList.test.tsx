import { render, screen } from "@testing-library/react";
import { TopUsersList } from "./TopUsersList";

test("按 session 时长渲染用户", () => {
  render(
    <TopUsersList
      users={[
        { user: "alice", session_sec: 3600 * 5, host_count: 3 },
        { user: "bob", session_sec: 3600, host_count: 1 },
      ]}
    />,
  );
  expect(screen.getByTestId("top-users-list")).toBeInTheDocument();
  expect(screen.getByTestId("top-user-alice")).toHaveTextContent("alice");
  expect(screen.getByTestId("top-user-alice")).toHaveTextContent("3 台");
  expect(screen.getByTestId("top-user-bob")).toHaveTextContent("bob");
});

test("空列表显示提示", () => {
  render(<TopUsersList users={[]} />);
  expect(screen.getByTestId("top-users-list")).toHaveTextContent("没有 session 记录");
});

test("loading 显示占位", () => {
  render(<TopUsersList loading />);
  expect(screen.getByTestId("top-users-list")).toHaveTextContent("加载中");
});
