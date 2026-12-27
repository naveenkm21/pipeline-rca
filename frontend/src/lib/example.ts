/** Measured result of the bundled smart meters sample (sample_data/05_smart_meters), shown on the public pages. */
export const EXAMPLE = {
  path: ["raw_readings", "stg_readings", "fct_consumption", "agg_daily_consumption", "energy_dashboard"],
  graph: {
    nodes: [
      { key: "raw_readings", name: "Raw Readings" }, { key: "stg_readings", name: "Cleaned Readings" }, { key: "fct_consumption", name: "Consumption" },
      { key: "agg_daily_consumption", name: "Daily Consumption" }, { key: "energy_dashboard", name: "Energy Dashboard" },
    ],
    edges: [],
  },
  notes: { raw_readings: "×1,002", stg_readings: "×1,002", fct_consumption: "×1,016", agg_daily_consumption: "×1,016" },
}
