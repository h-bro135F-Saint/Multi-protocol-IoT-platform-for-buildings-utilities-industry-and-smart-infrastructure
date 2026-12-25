"use client";

import { DeviceForm } from "@/components/device-form";
import { useI18n } from "@/lib/i18n";

export default function NewDevicePage() {
  const { t } = useI18n();
  return <><h1>{t.addDevice}</h1><section className="panel"><DeviceForm /></section></>;
}
