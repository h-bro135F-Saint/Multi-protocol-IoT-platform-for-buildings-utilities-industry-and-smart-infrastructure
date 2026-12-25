"use client";

import { useState } from "react";
import { ApiError, call } from "@/lib/api";
import { setLanguage, useI18n } from "@/lib/i18n";

export default function Login() {
  const { t, lang } = useI18n();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: React.SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    try {
      await call("auth/login", { email: form.get("email"), password: form.get("password") });
      window.location.assign("/");
    } catch (e) {
      setError(e instanceof ApiError && e.status === 401 ? t.errors.signIn : t.errors.network);
      setBusy(false);
    }
  }

  return (
    <div className="login">
      <form onSubmit={submit}>
        <h1>{t.product}</h1>
        <label>{t.email}<input name="email" type="email" autoComplete="username" required dir="ltr" /></label>
        <label>{t.password}<input name="password" type="password" autoComplete="current-password" required dir="ltr" /></label>
        {error && <p className="error" role="alert">{error}</p>}
        <button className="primary" disabled={busy}>{t.signIn}</button>
        <button type="button" className="plain" lang={lang === "ar" ? "en" : "ar"} onClick={() => setLanguage(lang === "ar" ? "en" : "ar")}>{t.switchLanguage}</button>
      </form>
    </div>
  );
}
