import { AlertCircle } from "lucide-react";

interface ErrorAlertProps {
  message: string;
  code?: string;
}

export function ErrorAlert({ message, code }: ErrorAlertProps) {
  return (
    <div className="alert alert-err" role="alert">
      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
        <AlertCircle size={16} aria-hidden="true" />
        <span>
          {code ? <strong className="mono">[{code}] </strong> : null}
          {message}
        </span>
      </div>
    </div>
  );
}
