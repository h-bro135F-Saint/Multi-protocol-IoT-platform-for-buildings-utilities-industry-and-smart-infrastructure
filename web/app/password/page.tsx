"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { NewPassword } from "@/components/account";
import { useSubmit } from "@/components/form";
import { ApiError, call } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

/** Where the link of an invitation or a forgotten password leads. The secret stands after the #, which reaches no server log. */
export default function PasswordPage() {
  const { t } = useI18n();
  const [token, setToken] = useState<string>();
  const [link, setLink] = useState<{ kind: "invite" | "reset"; email: string } | "gone" | "later">();
  useEffect(() => {
    const secret = window.location.hash.slice(1);
    setToken(secret);
    call<{ kind: "invite" | "reset"; email: string }>("auth/link", { token: secret }).then((found) => {
      setLink(found);
      window.history.replaceState(null, "", window.location.pathname);
    }, (e) => setLink(e instanceof ApiError ? "gone" : "later"));
  }, []);
  const save = useSubmit(async (form) => {
    if (form.get("password") !== form.get("again")) throw new ApiError(422, "different");
    await call("auth/link/password", { token, password: form.get("password") });
  });
  return (
    <div className="login">
      {typeof link !== "object" ? <div className="stack"><h1>{t.account.choosePassword}</h1>
        <p role="status">{!link ? t.loading : link === "gone" ? t.account.linkGone : t.errors.network}</p>
        {link === "gone" && <Link href="/login?forgot">{t.account.newLink}</Link>}</div>
        : save.done ? <div className="stack"><h1>{t.account.passwordSaved}</h1><Link className="button" href="/login">{t.signIn}</Link></div> : (
          <form onSubmit={save.onSubmit}>
            <h1>{link.kind === "invite" ? t.account.welcome : t.account.choosePassword}</h1>
            <input type="email" name="email" autoComplete="username" value={link.email} readOnly dir="ltr" aria-label={t.email} />
            <NewPassword />
            {save.problem}
            <button className="primary" disabled={save.busy}>{t.save}</button>
          </form>
        )}
    </div>
  );
}
