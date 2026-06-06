import { Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import DashboardPage from "./pages/DashboardPage";
import HostDetailPage from "./pages/HostDetailPage";
import SettingsPage from "./pages/SettingsPage";
import AboutPage from "./pages/AboutPage";
import { ToastProvider } from "./components/ui/Toast";

export default function App() {
  return (
    <div data-testid="app-root">
      <ToastProvider>
        <Routes>
          <Route element={<Layout />}>
            <Route path="/" element={<DashboardPage />} />
            <Route path="/hosts/:id" element={<HostDetailPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="/about" element={<AboutPage />} />
          </Route>
        </Routes>
      </ToastProvider>
    </div>
  );
}
