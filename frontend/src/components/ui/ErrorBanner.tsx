import { AlertTriangle, RefreshCw } from "lucide-react";
import { Icon } from "./Icon";
import { Button } from "./Button";

interface Props {
  message: string | null;
  onRetry?: () => void;
}

export function ErrorBanner({ message, onRetry }: Props) {
  if (!message) return null;
  return (
    <div
      role="alert"
      data-testid="error-banner"
      className="flex items-center gap-2 px-3 py-2 rounded-md
                 bg-[rgba(244,63,94,.10)] border border-[rgba(244,63,94,.30)] text-rose-300"
    >
      <Icon as={AlertTriangle} size={16} />
      <span className="text-sm flex-1">{message}</span>
      {onRetry && (
        <Button variant="secondary" size="sm" icon={RefreshCw} onClick={onRetry} data-testid="error-retry">
          重试
        </Button>
      )}
    </div>
  );
}
