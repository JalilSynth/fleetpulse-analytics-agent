type Format = "integer" | "percent" | "decimal";
type Slice = "all" | "member" | "casual" | "electric" | "classic";
type MetricKey = "trips" | "member_share" | "ebike_share" | "median_duration_min" | "incident_trips" | "incident_rate";
type MonthRow = { month: string } & Record<MetricKey, number>;
interface Day {
  date: string; trips: number; expected: number | null; z: number | null;
  tmax: number; rain: number; snow: number; holiday: string | null; alert: boolean;
}
/** name, lat, lng, net outflow, trips, trips a year earlier, incident trips */
type Station = [string, number, number, number, number, number | null, number];
interface Dashboard {
  months: string[];
  metrics: Record<string, { label: string; description: string; format: Format }>;
  monthly: Record<Slice, MonthRow[]>;
  heat: Record<Slice, Record<string, number[][]>>;
  days: Day[];
  alert_backtest: { days_scored: number };
  stations: Station[];
  stations_month: string;
  quality: { trips: number };
}
type Cell = string | number | boolean | null;
interface Answer {
  question: string; status: "answered" | "refused" | "failed"; route: string | null; sql: string | null;
  columns: string[]; rows: Cell[][]; message: string; note: string; outcome?: string; seconds: number;
}
interface StrategyScore { answerable: number; correct: number; wrong: number; declined: number; must_refuse: number; refused_ok: number; by_kind: Record<string, string> }
interface Evaluation { model: string; summary: Record<string, StrategyScore> }
