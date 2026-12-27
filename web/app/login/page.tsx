"use client";

import { useEffect, useState } from "react";
import { useErrorText } from "@/components/ui";
import { ApiError, call } from "@/lib/api";
import { setLanguage, useI18n } from "@/lib/i18n";
import type { Me } from "@/lib/types";

export default function Login() {
  const { t, lang } = useI18n();
  const errorText = useErrorText();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [step, setStep] = useState<"password" | "code" | "forgot" | "sent">("password");
  useEffect(() => { if (window.location.search === "?forgot") setStep("forgot"); }, []);

  function go(next: typeof step) {
    setError("");
    setStep(next);
  }

  async function submit(event: React.SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    try {
      if (step === "forgot") {
        await call("auth/forgot", { email: form.get("email") });
        go("sent");
        setBusy(false);
        return;
      }
      await call("auth/login", { email: form.get("email"), password: form.get("password"), code: form.get("code") ?? "" });
      const me = await call<Me>("auth/me");
      const next = new URLSearchParams(window.location.search).get("next") ?? "/";
      // Only a page of this site: an address such as //other.example would lead away from it.
      const local = new URL(next, window.location.origin);
      const path = local.origin === window.location.origin && next.startsWith("/") ? local.pathname + local.search : "/";
      window.location.assign(path === "/" && me.role === "technician" ? "/jobs" : path);
    } catch (e) {
      if (e instanceof ApiError && e.detail === "Code needed") go("code");
      else setError(e instanceof ApiError && e.detail === "Wrong email or password" ? t.errors.signIn : errorText(e));
      setBusy(false);
    }
  }

  if (step === "sent") return (
    <div className="login"><div className="stack"><h1>{t.account.lookInMail}</h1><p>{t.account.lookInMailHint}</p>
      <button className="plain" onClick={() => go("password")}>{t.account.back}</button></div></div>
  );
  return (
    <div className="login">
      <form onSubmit={submit}>
        <h1>{step === "forgot" ? t.account.forgot : t.product}</h1>
        {/* The first two stay in the form while the code is asked for, so that all three go together. */}
        <label hidden={step === "code"}>{t.email}<input name="email" type="email" autoComplete="username" required dir="ltr" /></label>
        {step !== "forgot" && <label hidden={step === "code"}>{t.password}<input name="password" type="password" autoComplete="current-password" required dir="ltr" /></label>}
        {step === "code" && <label>{t.account.code}<input name="code" inputMode="text" autoComplete="one-time-code" required maxLength={20} dir="ltr" autoFocus /><small className="soft">{t.account.codeHint}</small></label>}
        {error && <p className="error" role="alert">{error}</p>}
        <button className="primary" disabled={busy}>{step === "forgot" ? t.account.sendLink : t.signIn}</button>
        {step === "password" ? <button type="button" className="plain" onClick={() => go("forgot")}>{t.account.forgot}</button>
          : <button type="button" className="plain" onClick={() => go("password")}>{t.account.back}</button>}
        <button type="button" className="plain" lang={lang === "ar" ? "en" : "ar"} onClick={() => setLanguage(lang === "ar" ? "en" : "ar")}>{t.switchLanguage}</button>
      </form>
    </div>
  );
}
