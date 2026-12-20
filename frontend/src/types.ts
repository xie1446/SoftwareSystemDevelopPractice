export interface Page<T> {
  items: T[]
  total: number
  page: number
  size: number
}

export interface Version {
  year: number
  ver: number
  base_l: number
  base_g1: number
  grad_step: number
  grad_cnt: number
  ctrl_b1: number
  ctrl_b2: number
  ctrl_b3: number
  ctrl_b4: number
  zz_rate: number
  p2_rate: number
  status: number
  remark?: string
  [k: string]: unknown
}

export interface RunRow {
  run_id: number
  run_code: string
  year: number
  ver: number
  scope_batch: number
  scope_text?: string
  completed_batches?: number[]
  continue_from?: number | null
  mode: number
  rerun_of: number | null
  status: number
  status_text: string
  oper: string
  started_at: string | null
  finished_at: string | null
  remark: string | null
  admitted: number
  transfer_cnt: number
  transfer_out?: number
  actual_remain?: number | null
  is_active?: boolean
  has_snapshot?: boolean
  viewable?: boolean
  [k: string]: unknown
}

export interface Totals {
  plans: number
  init: number
  tin: number
  eff: number
  admitted: number
  remain: number
}

export interface QuotaSummary {
  plans: number
  init_quota: number
  transfer_in: number
  transfer_out: number
  eff_quota: number
  net_eff_quota?: number
  admitted: number
  remain: number
  booked_remain: number
  actual_remain: number
  rate: number
  plan_rate?: number
  actual_rate: number
  students?: number
  admit_rate?: number
}

export interface CheckRow {
  code: string
  title: string
  ok: boolean
  detail: string
}

export interface PrecheckRow {
  code: string
  name: string
  level: string
  rows: number
  sample: unknown[]
  ok: boolean
}

export interface Volunteer {
  batch: number
  vol_no: number
  school_id: string
  school_name?: string
  plan_id: number | null
  plan_quota?: number | null
  ctrl_line?: number | null
  conclusion: 'ADMITTED' | 'REJECTED' | 'EXITED'
  reason_code: string | null
  quota_before: number | null
  quota_after: number | null
  seq_no: number | null
  evidence: 'bid_log' | 'derived'
}

export interface BatchTrack {
  batch: number
  volunteers: Volunteer[]
  note: string | null
}

export interface TrackData {
  run: RunRow
  student: {
    student_id: string
    name: string
    junior_id: string
    junior_name: string
    total_score: number
    tie_no: number
  }
  params: { L: number; G1: number; STEP: number; K: number }
  gradient: number | null
  admitted: { plan_id: number; batch: number; vol_no: number; grad_no: number; seq_no: number } | null
  final: 'ADMITTED' | 'UNADMITTED'
  final_reason: string | null
  batches: BatchTrack[]
}

export interface SchoolRow {
  school_id: string
  school_name: string
  school_type: 'H' | 'J'
  district: string | null
  recv_batch: number | null
  zz_flag: number
  total_quota: number | null
  status: number
  plan_cnt: number
}

export interface PlanRow {
  plan_id: number
  year: number
  ver: number
  school_id: string
  school_name: string
  batch: number
  category: string
  junior_id: string | null
  junior_name: string | null
  init_quota: number
  ctrl_line: number
  status: number
  transfer_in: number
  transfer_out?: number
  eff_quota: number
  admitted: number
  remain: number
  actual_remain?: number
  rate: number
  min_score?: number | string
  min_score_tie_no?: number | string
  last_student?: string
  last_student_id?: string | number
  last_score?: number | string
  last_total_score?: number | string
  last_vol_no?: number | string
  last_tie_no?: number | string
  last_student_tie_no?: number | string
  last_grad_no?: number | string
  last_seq_no?: number | string
  [k: string]: unknown
}

export interface PlanStatsRow extends PlanRow {
  min_score: number | string
  min_score_tie_no: number | string
  last_student: string
  last_student_id: string | number
  last_score: number | string
  last_total_score?: number | string
  last_vol_no: number | string
  last_tie_no: number | string
  last_student_tie_no?: number | string
  last_grad_no?: number | string
  last_seq_no?: number | string
}

export interface RunProgress {
  run_id: number
  status: number
  status_text: string
  admitted: number
  current_batch?: number | null
  current_grad?: number | null
  current_vol?: number | null
  current_plan_id?: number | null
  current_action?: string | null
  current_student_id?: string | null
  current_quota_before?: number | null
  current_quota_after?: number | null
  current_remain?: number | null
  stage?: string
  rounds?: number
  updated_at?: string
  note?: string
  last_round?: unknown
}

export interface StudentRow {
  student_id: string
  name: string
  junior_id: string
  junior_name: string
  total_score: number
  tie_no: number
  status: number
  last_plan_id: number | null
}

export interface SummaryRow {
  year: number
  ver: number
  school_id: string
  batch: number
  plan_cnt: number
  eff_quota: number
  admitted: number
  remain: number
  transfer_out?: number
  actual_remain?: number
  min_score: number | null
  last_student: string | null
  last_score: number | null
}

export interface DetailRow {
  run_id: number
  student_id: string
  student_name: string
  junior_name: string
  batch: number
  grad_no: number
  vol_no: number
  plan_id: number
  school_id: string
  school_name: string
  category: string
  junior_id: string | null
  seq_no: number
  total_score: number
  tie_no: number
}

export interface ResultData {
  run: RunRow
  totals: Totals
  quota_summary?: QuotaSummary
  summary: SummaryRow[]
  details: DetailRow[]
  unadmitted: Array<{ student_id: string; student_name: string; total_score: number; reason_code: string }>
  checks: CheckRow[]
}