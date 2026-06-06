import { SettingsForm } from "../components/SettingsForm";

export default function SettingsPage() {
  return (
    <div data-testid="page-settings" className="space-y-4">
      <h2 className="text-xl font-semibold">设置</h2>
      <SettingsForm />
    </div>
  );
}
