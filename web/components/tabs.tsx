"use client";

import { useState } from "react";
import { useI18n } from "@/lib/i18n";

export const useReportTabs = (): [string, string][] => {
  const { t } = useI18n();
  return [["/reports", t.reports.title], ["/reports/schedules", t.reports.schedules], ["/reports/settings", t.reports.settings]];
};

export const usePlanningTabs = (): [string, string][] => {
  const { t } = useI18n();
  return [["/maintenance", t.maintenance], ["/early", t.early.title], ["/programmes", t.planning.programmes], ["/collection", t.planning.rounds]];
};

export const usePeopleTabs = (): [string, string][] => {
  const { t } = useI18n();
  return [["/people", t.account.people], ["/people/log", t.account.log]];
};

/** Asks once more before something is gone. */
export function Remove({ label, busy, onRemove }: { label: string; busy: boolean; onRemove: () => void }) {
  const { t } = useI18n();
  const [sure, setSure] = useState(false);
  return sure ? <span className="row tight"><span>{t.planning.confirmDelete}</span><button disabled={busy} onClick={onRemove}>{t.delete}</button><button className="plain" onClick={() => setSure(false)}>{t.cancel}</button></span>
    : <button className="plain" aria-label={label} onClick={() => setSure(true)}>{t.delete}</button>;
}
