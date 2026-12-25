"use client";

import { useEffect, useState } from "react";
import { useApi } from "./api";
import type { Me } from "./types";

const KEY = "me";

/** Who is signed in. Remembered on the device, because the technician's page also opens without signal. */
export function useMe(): Me | undefined {
  const { data } = useApi<Me>("auth/me");
  const [kept, setKept] = useState<Me>();
  useEffect(() => {
    try {
      if (data) localStorage.setItem(KEY, JSON.stringify(data));
      else setKept(JSON.parse(localStorage.getItem(KEY) ?? "null") ?? undefined);
    } catch { /* storage switched off: the page then needs signal */ }
  }, [data]);
  return data ?? kept;
}

export const forgetMe = () => {
  try {
    localStorage.removeItem(KEY);
  } catch { /* nothing was kept */ }
};
