import { Lock } from "lucide-react";
import { SettingsForm } from "../components/SettingsForm";
import { Icon } from "../components/ui/Icon";

export default function SettingsPage() {
  return (
    <div data-testid="page-settings" className="space-y-4">
      <h2 className="text-xl font-semibold">设置</h2>
      <div
        data-testid="settings-readonly-banner"
        className="flex items-center gap-2 rounded-lg border border-border bg-surface-2 px-3 py-2
                   text-[12px] text-fg-muted"
      >
        <Icon as={Lock} size={14} className="text-fg-subtle shrink-0" aria-hidden="true" />
        <span>
          设置暂只读 · 如需调整请通过 <code className="font-mono text-fg">PATCH /api/settings</code> 或直接改 DB
        </span>
      </div>
      <fieldset
        disabled
        aria-disabled="true"
        className="opacity-60 pointer-events-none select-none"
      >
        <SettingsForm />
      </fieldset>
    </div>
  );
}
