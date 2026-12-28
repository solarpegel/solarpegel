# Registers

Holding registers the server reads. Addresses, types and scales come from the [official integration](https://github.com/solakon-de/solakon-one-homeassistant) (MIT, see [licenses](../licenses/solakon-one-homeassistant.txt)). Generated from [registers.py](../solarpegel/registers.py).

## Device

| Register | Name | Type | Divisor | Unit |
|---|---|---|---|---|
| 30000 | `model_name` | str | 1 |  |
| 30016 | `serial` | str | 1 |  |
| 36001 | `fw_master` | u16 | 1 |  |
| 36002 | `fw_slave` | u16 | 1 |  |
| 36003 | `fw_manager` | u16 | 1 |  |
| 39053 | `rated_power` | i32 | 1 | W |
| 39055 | `max_power` | i32 | 1 | W |

## Readings

| Register | Name | Type | Divisor | Unit |
|---|---|---|---|---|
| 37611 | `bat_bms_temp` | i16 | 10 | °C |
| 37617 | `bat_temp` | i16 | 10 | °C |
| 37618 | `bat_temp_min` | i16 | 10 | °C |
| 37619 | `bat_cell_v_max` | u16 | 1 | mV |
| 37620 | `bat_cell_v_min` | u16 | 1 | mV |
| 37624 | `bat_soh` | u16 | 1 | % |
| 39063 | `status_1` | u16 | 1 |  |
| 39065 | `status_3` | u32 | 1 |  |
| 39067 | `alarm_1` | u16 | 1 |  |
| 39068 | `alarm_2` | u16 | 1 |  |
| 39069 | `alarm_3` | u16 | 1 |  |
| 39070 | `pv1_voltage` | i16 | 10 | V |
| 39071 | `pv1_current` | i16 | 100 | A |
| 39072 | `pv2_voltage` | i16 | 10 | V |
| 39073 | `pv2_current` | i16 | 100 | A |
| 39074 | `pv3_voltage` | i16 | 10 | V |
| 39075 | `pv3_current` | i16 | 100 | A |
| 39076 | `pv4_voltage` | i16 | 10 | V |
| 39077 | `pv4_current` | i16 | 100 | A |
| 39118 | `pv_power_total` | i32 | 1 | W |
| 39123 | `grid_r_voltage` | i16 | 10 | V |
| 39126 | `inv_r_current` | i32 | 1000 | A |
| 39134 | `grid_power` | i32 | 1 | W |
| 39136 | `reactive_power` | i32 | 1000 | kvar |
| 39138 | `power_factor` | i16 | 1000 |  |
| 39139 | `grid_frequency` | i16 | 100 | Hz |
| 39141 | `internal_temp` | i16 | 10 | °C |
| 39168 | `meter_active_power` | i32 | 1 | W |
| 39227 | `bat_voltage` | i16 | 10 | V |
| 39230 | `bat_power` | i32 | 1 | W |
| 39279 | `pv1_power` | i32 | 1 | W |
| 39281 | `pv2_power` | i32 | 1 | W |
| 39283 | `pv3_power` | i32 | 1 | W |
| 39285 | `pv4_power` | i32 | 1 | W |
| 39424 | `bat_soc` | i16 | 1 | % |
| 39601 | `energy_pv_total` | u32 | 100 | kWh |
| 39603 | `energy_pv_today` | u32 | 100 | kWh |
| 39605 | `energy_bat_charge` | u32 | 100 | kWh |
| 39609 | `energy_bat_discharge` | u32 | 100 | kWh |
| 39621 | `inverter_output_total` | u32 | 100 | kWh |
| 39623 | `inverter_output_today` | u32 | 100 | kWh |
| 39625 | `inverter_input_total` | u32 | 100 | kWh |
| 39627 | `inverter_input_today` | u32 | 100 | kWh |

## Settings

| Register | Name | Type | Divisor | Unit |
|---|---|---|---|---|
| 46001 | `remote_control` | u16 | 1 |  |
| 46607 | `max_charge_current` | i16 | 10 | A |
| 46608 | `max_discharge_current` | i16 | 10 | A |
| 46609 | `min_soc` | u16 | 1 | % |
| 46610 | `max_soc` | u16 | 1 | % |
| 46611 | `min_soc_ongrid` | u16 | 1 | % |
| 46613 | `eps_mode` | u16 | 1 |  |
| 46616 | `export_power_limit` | i32 | 1 | W |
| 49203 | `work_mode` | u16 | 1 |  |
