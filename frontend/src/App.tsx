import { useEffect, useRef } from "react";
import { Route, Routes, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { Layout } from "./components/Layout";
import DashboardPage from "./pages/DashboardPage";
import HostDetailPage from "./pages/HostDetailPage";
import InsightsPage from "./pages/InsightsPage";
import SettingsPage from "./pages/SettingsPage";
import AboutPage from "./pages/AboutPage";
import { ToastProvider } from "./components/ui/Toast";
import { mergeFromStore, paramsFromSearch } from "./lib/filters";
import { loadFilters, saveFilters } from "./lib/localStore";

function FilterPersistence() {
  const location = useLocation();
  const navigate = useNavigate();
  const [sp] = useSearchParams();
  const initialized = useRef(false);

  useEffect(() => {
    if (location.pathname !== "/") return;

    const current = new URLSearchParams(sp);
    const stored = loadFilters();

    if (!initialized.current) {
      initialized.current = true;
      const merged = mergeFromStore(current, stored);
      const nextSearch = merged.toString();
      if (nextSearch !== current.toString()) {
        navigate(
          {
            pathname: location.pathname,
            search: nextSearch ? `?${nextSearch}` : "",
            hash: location.hash,
          },
          { replace: true },
        );
        return;
      }
    }

    if (!stored && current.toString() === "") return;

    const filters = paramsFromSearch(current);
    saveFilters({
      window: filters.window,
      state: filters.state,
      category: filters.category,
      group: filters.group,
      q: filters.q,
      sort: filters.sort,
      sortDir: filters.sortDir,
      localTags: stored?.localTags ?? [],
    });
  }, [location.hash, location.pathname, navigate, sp]);

  return null;
}

export default function App() {
  return (
    <div data-testid="app-root">
      <ToastProvider>
        <FilterPersistence />
        <Routes>
          <Route element={<Layout />}>
            <Route path="/" element={<DashboardPage />} />
            <Route path="/hosts/:id" element={<HostDetailPage />} />
            <Route path="/insights" element={<InsightsPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="/about" element={<AboutPage />} />
          </Route>
        </Routes>
      </ToastProvider>
    </div>
  );
}
