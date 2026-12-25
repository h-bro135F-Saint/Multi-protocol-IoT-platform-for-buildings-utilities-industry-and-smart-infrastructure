export const MODEL_TONES = { awaiting_datasheet: "off", simulated: "warning", certified: "good", generic: "off" } as const;
export const PROTOCOLS: Record<string, string> = { lorawan: "LoRaWAN", modbus: "Modbus", bacnet: "BACnet", mqtt: "MQTT" };
