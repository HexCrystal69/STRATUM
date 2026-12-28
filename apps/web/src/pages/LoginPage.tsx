import React, { useState } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { Lock } from "lucide-react";
import { useAuth } from "../features/auth/AuthContext";
import { ApiError } from "../api/client";
import { ErrorAlert } from "../components/ErrorAlert";

export function LoginPage() {
  const { user, login } = useAuth();
  const location = useLocation();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<{ message: string; code?: string } | null>(null);

  if (user) {
    const dest = (location.state as { from?: string } | null)?.from ?? "/";
    return <Navigate to={dest} replace />;
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!username.trim() || !password) {
      setError({ message: "Username and password are required." });
      return;
    }
    setSubmitting(true);
    try {
      await login({ username: username.trim(), password });
    } catch (err) {
      if (err instanceof ApiError) {
        setError({ message: err.message, code: err.code });
      } else {
        setError({ message: "Unable to reach the STRATUM API. Check service status." });
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="login-shell">
      <div className="login-card">
        <div className="brand-mark" style={{ marginBottom: 10 }}>
          <span className="brand-glyph" aria-hidden="true">
            S
          </span>
          <span>STRATUM</span>
        </div>
        <h1 style={{ fontSize: 20, margin: "0 0 6px" }}>Sign in to Platform Console</h1>
        <p className="muted" style={{ margin: "0 0 22px", fontSize: 13 }}>
          Authenticate with your locally provisioned account. No default public credentials exist.
        </p>

        {error ? <ErrorAlert message={error.message} code={error.code} /> : null}

        <form onSubmit={(e) => void handleSubmit(e)} noValidate>
          <div className="form-field">
            <label htmlFor="username">Username</label>
            <input
              id="username"
              name="username"
              type="text"
              className="input"
              autoComplete="username"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              disabled={submitting}
              required
            />
          </div>

          <div className="form-field">
            <label htmlFor="password">Password</label>
            <input
              id="password"
              name="password"
              type="password"
              className="input"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              disabled={submitting}
              required
            />
          </div>

          <button
            type="submit"
            className="btn btn-primary btn-full"
            disabled={submitting}
            style={{ marginTop: 6 }}
          >
            <Lock size={15} aria-hidden="true" />
            <span>{submitting ? "Signing in…" : "Sign in"}</span>
          </button>
        </form>

        <p className="subtle" style={{ marginTop: 18, marginBottom: 0 }}>
          Phase 01 Foundation · Cookie session + CSRF protected
        </p>
      </div>
    </div>
  );
}
