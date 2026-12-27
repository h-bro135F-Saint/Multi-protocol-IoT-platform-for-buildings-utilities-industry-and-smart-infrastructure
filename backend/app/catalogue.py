"""The 38 catalogue entries in nine families, as listed in the master plan.

What is known about each model, and what is missing, is in adapters/support.yaml.
"""

# family key, English, Arabic, [(model key, English, Arabic)]
# Not in the catalogue: for equipment of other makers.
OTHER = ("other", "Other devices", "أجهزة أخرى", [("mqtt_device", "Other MQTT device", "جهاز MQTT آخر"),
                                                        ("own_meter_node", "Our meter and tank reader (prototype)", "قارئ العدادات والخزان من إنتاجنا (نموذج أولي)")])

FAMILIES = [
    ("energy", "Energy meters", "عدادات الطاقة", [
        ("energy_single_phase_din", "Single-phase DIN-rail Modbus meter", "عداد أحادي الطور لسكة DIN"),
        ("energy_three_phase_din", "Three-phase LoRaWAN DIN-rail meter", "عداد ثلاثي الأطوار لسكة DIN"),
        ("energy_single_phase_wall", "Single-phase wall-mount meter", "عداد أحادي الطور جداري"),
        ("energy_three_phase_wall", "Three-phase LoRaWAN wall-mount meter", "عداد ثلاثي الأطوار جداري"),
        ("energy_three_phase_panel", "Three-phase LoRaWAN panel meter", "عداد ثلاثي الأطوار للوحات"),
    ]),
    ("water", "Water metering and leak detection", "عدادات المياه وكشف التسرب", [
        ("water_level_lorawan", "Water level LoRaWAN sensor", "حساس منسوب المياه"),
        ("water_meter_battery", "Battery operated water meter", "عداد مياه ببطارية"),
        ("water_meter_12v", "12VDC powered water meter", "عداد مياه 12 فولت"),
        ("leak_detector", "Water leak detection LoRaWAN device", "كاشف تسرب المياه"),
    ]),
    ("thermostat", "Smart thermostats", "منظمات الحرارة الذكية", [
        ("thermostat_touchscreen", "Touchscreen LoRaWAN smart thermostat", "منظم حرارة بشاشة لمس"),
        ("thermostat_button", "Button press LoRaWAN thermostat", "منظم حرارة بأزرار"),
    ]),
    ("air_quality", "Air quality sensors", "حساسات جودة الهواء", [
        ("iaq_3in1", "3-in-1 indoor air quality sensor", "حساس هواء داخلي 3 في 1"),
        ("iaq_7in1_indoor", "7-in-1 indoor air quality sensor", "حساس هواء داخلي 7 في 1"),
        ("iaq_8in1_indoor", "8-in-1 indoor LoRaWAN air quality sensor", "حساس هواء داخلي 8 في 1"),
        ("iaq_7in1_outdoor", "7-in-1 outdoor LoRaWAN air quality sensor", "حساس هواء خارجي 7 في 1"),
    ]),
    ("hvac", "HVAC and building sensors", "حساسات التكييف والمباني", [
        ("hvac_edge_controller_mai_2026", "Edge controller MAI-2026", "وحدة تحكم طرفية MAI-2026"),
        ("hvac_motorized_valve", "Motorized valve", "صمام بمحرك"),
        ("hvac_duct_temp_humidity", "Duct temperature and humidity sensor", "حساس حرارة ورطوبة المجرى"),
        ("hvac_duct_co2", "Duct CO₂ sensor", "حساس ثاني أكسيد الكربون للمجرى"),
        ("hvac_differential_pressure", "Differential pressure sensor", "حساس فرق الضغط"),
        ("hvac_actuator_control", "Actuator control", "وحدة تحكم بالمشغلات"),
        ("hvac_air_velocity", "Air velocity sensor", "حساس سرعة الهواء"),
        ("hvac_digital_input", "Digital input module", "وحدة مداخل رقمية"),
        ("hvac_digital_output", "Digital output module", "وحدة مخارج رقمية"),
        ("hvac_analog_input", "Analog input module", "وحدة مداخل تماثلية"),
        ("hvac_analog_output", "Analog output module", "وحدة مخارج تماثلية"),
    ]),
    ("converter", "Protocol converters", "محولات البروتوكول", [
        ("converter_bacnet_to_mqtt", "BACnet-to-MQTT converter", "محول BACnet إلى MQTT"),
        ("converter_mqtt_to_bacnet", "MQTT-to-BACnet converter", "محول MQTT إلى BACnet"),
        ("converter_modbus_to_lorawan", "Modbus-to-LoRaWAN converter", "محول Modbus إلى LoRaWAN"),
    ]),
    ("gateway", "Gateways", "البوابات", [
        ("gateway_lorawan_outdoor", "LoRaWAN outdoor gateway", "بوابة LoRaWAN خارجية"),
        ("gateway_rf", "RF gateway", "بوابة ترددات راديوية"),
        ("gateway_iot_industrial", "IoT gateway", "بوابة إنترنت الأشياء"),
    ]),
    ("streetlight", "Streetlight controllers", "وحدات التحكم بإنارة الشوارع", [
        ("streetlight_single_pole", "Single pole LoRaWAN controller", "وحدة تحكم بقناة واحدة"),
        ("streetlight_double_pole", "Double pole LoRaWAN controller", "وحدة تحكم بقناتين"),
    ]),
    ("waste", "Smart waste sensors", "حساسات النفايات الذكية", [
        ("waste_level", "Waste level sensor", "حساس مستوى النفايات"),
        ("waste_weight", "Weight sensor", "حساس الوزن"),
        ("waste_proxy", "Proxy sensor", "حساس التقارب"),
        ("waste_gps", "GPS device", "جهاز تحديد المواقع"),
    ]),
]
