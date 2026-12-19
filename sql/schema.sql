-- 广州中考公办高中录取模拟系统  数据库结构（SQLite 3.40+ 方言）
-- 对应《建模与预测试阶段说明书》3.3 字段表 / 3.5 建表脚本 / 3.6 视图
-- 与 MySQL 版的差异仅限方言：无 ENUM（改 CHECK）、无 VARCHAR 长度强制（改 TEXT）、
-- 自增改 INTEGER PRIMARY KEY、AUTO_INCREMENT 去掉、COMMENT 与 ENGINE 去掉、
-- 索引从 CREATE TABLE 内挪到独立 CREATE INDEX。
-- 外键需要连接时执行 PRAGMA foreign_keys=ON，否则不生效。

PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------- 1 sys_version
CREATE TABLE sys_version (
  year         INTEGER NOT NULL,
  ver          INTEGER NOT NULL,
  base_l       INTEGER NOT NULL,
  base_g1      INTEGER NOT NULL,
  grad_step    INTEGER NOT NULL DEFAULT 40,
  grad_cnt     INTEGER NOT NULL,
  ctrl_b1      INTEGER NOT NULL,
  ctrl_b2      INTEGER NOT NULL,
  ctrl_b3      INTEGER NOT NULL,
  ctrl_b4      INTEGER NOT NULL,
  zz_rate      INTEGER NOT NULL DEFAULT 10,
  p2_rate      INTEGER NOT NULL DEFAULT 50,
  seed         INTEGER,
  scale_cfg    TEXT,
  data_hash    TEXT,
  status       INTEGER NOT NULL DEFAULT 0,
  remark       TEXT,
  created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  published_at TEXT,
  PRIMARY KEY (year, ver),
  CONSTRAINT ck_ver_line CHECK (base_l > 0 AND base_l < base_g1 AND grad_step > 0),
  CONSTRAINT ck_ver_grad CHECK (grad_cnt >= 1),
  CONSTRAINT ck_ver_rate CHECK (zz_rate BETWEEN 0 AND 100 AND p2_rate BETWEEN 0 AND 100)
);

-- ---------------------------------------------------------------- 2 school
CREATE TABLE school (
  school_id    TEXT NOT NULL,
  school_name  TEXT NOT NULL,
  school_type  TEXT NOT NULL,
  district     TEXT,
  recv_batch   INTEGER,
  zz_flag      INTEGER NOT NULL DEFAULT 0,
  total_quota  INTEGER,
  status       INTEGER NOT NULL DEFAULT 1,
  created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  PRIMARY KEY (school_id),
  CONSTRAINT ck_school_type  CHECK (school_type IN ('H','J')),
  CONSTRAINT ck_school_batch CHECK (
      (school_type = 'H' AND recv_batch IN (3,4) AND total_quota IS NOT NULL)
   OR (school_type = 'J' AND recv_batch IS NULL AND total_quota IS NULL)),
  CONSTRAINT ck_school_zz    CHECK (zz_flag IN (0,1) AND (zz_flag = 0 OR school_type = 'H'))
);
CREATE INDEX idx_school_type ON school (school_type, recv_batch, status);

-- ---------------------------------------------------------------- 3 student
CREATE TABLE student (
  student_id   TEXT NOT NULL,
  name         TEXT NOT NULL,
  junior_id    TEXT NOT NULL,
  total_score  INTEGER NOT NULL,
  tie_no       INTEGER NOT NULL,
  year         INTEGER NOT NULL,
  ver          INTEGER NOT NULL,
  status       INTEGER NOT NULL DEFAULT 1,
  created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  PRIMARY KEY (student_id),
  CONSTRAINT uk_stu_tie   UNIQUE (year, ver, total_score, tie_no),
  CONSTRAINT fk_stu_junior FOREIGN KEY (junior_id) REFERENCES school (school_id),
  CONSTRAINT fk_stu_ver    FOREIGN KEY (year, ver)  REFERENCES sys_version (year, ver),
  CONSTRAINT ck_stu_score  CHECK (total_score BETWEEN 0 AND 810),
  CONSTRAINT ck_stu_tie    CHECK (tie_no >= 1)
);
CREATE INDEX idx_stu_junior ON student (junior_id);
CREATE INDEX idx_stu_bid    ON student (year, ver, total_score DESC, tie_no);

-- ---------------------------------------------------------------- 4 volunteer
CREATE TABLE volunteer (
  student_id     TEXT NOT NULL,
  batch          INTEGER NOT NULL,
  vol_no         INTEGER NOT NULL,
  school_id      TEXT NOT NULL,
  valid_flag     INTEGER NOT NULL DEFAULT 1,
  invalid_reason TEXT,
  created_at     TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  PRIMARY KEY (student_id, batch, vol_no),
  CONSTRAINT fk_v_stu    FOREIGN KEY (student_id) REFERENCES student (student_id),
  CONSTRAINT fk_v_school FOREIGN KEY (school_id)  REFERENCES school (school_id),
  CONSTRAINT ck_v_batch  CHECK (batch BETWEEN 1 AND 4),
  CONSTRAINT ck_v_no     CHECK (vol_no BETWEEN 1 AND 6)
);
CREATE INDEX idx_v_bid ON volunteer (batch, school_id, vol_no, student_id);
CREATE INDEX idx_v_stu ON volunteer (student_id, batch, vol_no);

-- ---------------------------------------------------------------- 5 plan
CREATE TABLE plan (
  plan_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  year         INTEGER NOT NULL,
  ver          INTEGER NOT NULL,
  school_id    TEXT NOT NULL,
  batch        INTEGER NOT NULL,
  category     TEXT NOT NULL,
  junior_id    TEXT,
  parent_id    INTEGER,
  init_quota   INTEGER NOT NULL,
  ctrl_line    INTEGER NOT NULL,
  status       INTEGER NOT NULL DEFAULT 1,
  created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  -- 生成列：把 NULL 归一成 '-'，才能进唯一键（SQLite 里 NULL 互不相等）
  junior_key   TEXT GENERATED ALWAYS AS (IFNULL(junior_id, '-')) STORED,
  CONSTRAINT uk_plan UNIQUE (year, ver, school_id, batch, category, junior_key),
  CONSTRAINT fk_plan_school FOREIGN KEY (school_id) REFERENCES school (school_id),
  CONSTRAINT fk_plan_junior FOREIGN KEY (junior_id) REFERENCES school (school_id),
  CONSTRAINT fk_plan_parent FOREIGN KEY (parent_id) REFERENCES plan (plan_id),
  CONSTRAINT fk_plan_ver    FOREIGN KEY (year, ver)  REFERENCES sys_version (year, ver),
  CONSTRAINT ck_plan_cat    CHECK (category IN ('ZZ','MB','TK')),
  CONSTRAINT ck_plan_map    CHECK (
      (category = 'ZZ' AND batch = 1)
   OR (category = 'MB' AND batch = 2)
   OR (category = 'TK' AND batch IN (3,4))),
  CONSTRAINT ck_plan_mb     CHECK ((category = 'MB') = (junior_id IS NOT NULL)),
  CONSTRAINT ck_plan_quota  CHECK (init_quota >= 0)
);
CREATE INDEX idx_plan_bid    ON plan (year, ver, batch, status, plan_id);
CREATE INDEX idx_plan_school ON plan (school_id, batch);

-- ---------------------------------------------------------------- 6 zz_qualification
CREATE TABLE zz_qualification (
  student_id     TEXT NOT NULL,
  school_id      TEXT NOT NULL,
  qual_status    INTEGER NOT NULL DEFAULT 1,
  rank_no        INTEGER NOT NULL,
  score_snapshot INTEGER,
  created_at     TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  PRIMARY KEY (student_id, school_id),
  CONSTRAINT uk_zz_rank    UNIQUE (school_id, rank_no),
  CONSTRAINT fk_zz_stu     FOREIGN KEY (student_id) REFERENCES student (student_id),
  CONSTRAINT fk_zz_school  FOREIGN KEY (school_id)  REFERENCES school (school_id),
  CONSTRAINT ck_zz_rank    CHECK (rank_no >= 1),
  CONSTRAINT ck_zz_status  CHECK (qual_status IN (0,1))
);
CREATE INDEX idx_zz_school ON zz_qualification (school_id, qual_status, rank_no);

-- ---------------------------------------------------------------- 7 sim_run
CREATE TABLE sim_run (
  run_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  run_code    TEXT NOT NULL,
  year        INTEGER NOT NULL,
  ver         INTEGER NOT NULL,
  scope_batch INTEGER NOT NULL DEFAULT 0,
  param_json  TEXT,
  mode        INTEGER NOT NULL DEFAULT 1,
  rerun_of    INTEGER,
  status      INTEGER NOT NULL DEFAULT 0,
  oper        TEXT NOT NULL,
  started_at  TEXT,
  finished_at TEXT,
  remark      TEXT,
  created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  CONSTRAINT uk_run_code  UNIQUE (run_code),
  CONSTRAINT fk_run_ver   FOREIGN KEY (year, ver) REFERENCES sys_version (year, ver),
  CONSTRAINT fk_run_rerun FOREIGN KEY (rerun_of)  REFERENCES sim_run (run_id),
  CONSTRAINT ck_run_scope  CHECK (scope_batch BETWEEN 0 AND 4),
  CONSTRAINT ck_run_mode   CHECK (mode IN (1,2)),
  CONSTRAINT ck_run_status CHECK (status IN (0,1,2,3,4))
);
CREATE INDEX idx_run_state ON sim_run (year, ver, status);

-- ---------------------------------------------------------------- 8 admission
CREATE TABLE admission (
  run_id      INTEGER NOT NULL,
  student_id  TEXT NOT NULL,
  plan_id     INTEGER NOT NULL,
  batch       INTEGER NOT NULL,
  grad_no     INTEGER NOT NULL,
  vol_no      INTEGER NOT NULL,
  seq_no      INTEGER NOT NULL,
  total_score INTEGER NOT NULL,
  tie_no      INTEGER NOT NULL,
  admitted_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  -- 主键就是 C1「一人一次」的数据库级落地
  PRIMARY KEY (run_id, student_id),
  CONSTRAINT uk_adm_seq UNIQUE (run_id, plan_id, seq_no),
  CONSTRAINT fk_adm_run  FOREIGN KEY (run_id)     REFERENCES sim_run (run_id),
  CONSTRAINT fk_adm_plan FOREIGN KEY (plan_id)    REFERENCES plan (plan_id),
  CONSTRAINT fk_adm_stu  FOREIGN KEY (student_id) REFERENCES student (student_id),
  CONSTRAINT ck_adm_seq  CHECK (seq_no >= 1),
  CONSTRAINT ck_adm_grad CHECK (grad_no >= 1),
  CONSTRAINT ck_adm_vol  CHECK (vol_no BETWEEN 1 AND 6)
);
CREATE INDEX idx_adm_plan  ON admission (run_id, plan_id, seq_no);
CREATE INDEX idx_adm_batch ON admission (run_id, batch, plan_id);

-- ---------------------------------------------------------------- 9 bid_log
CREATE TABLE bid_log (
  log_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id      INTEGER NOT NULL,
  batch       INTEGER NOT NULL,
  grad_no     INTEGER NOT NULL,
  vol_no      INTEGER NOT NULL,
  plan_id     INTEGER NOT NULL,
  student_id  TEXT,
  action      TEXT NOT NULL,
  reason_code TEXT,
  quota_before INTEGER NOT NULL,
  quota_after  INTEGER NOT NULL,
  seq_no      INTEGER,
  created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  CONSTRAINT fk_log_run  FOREIGN KEY (run_id)     REFERENCES sim_run (run_id),
  CONSTRAINT fk_log_plan FOREIGN KEY (plan_id)    REFERENCES plan (plan_id),
  CONSTRAINT fk_log_stu  FOREIGN KEY (student_id) REFERENCES student (student_id),
  CONSTRAINT ck_log_action CHECK (action IN ('ADMIT','REJECT','SKIP','FREEZE','TRANS')),
  CONSTRAINT ck_log_quota  CHECK (quota_before >= 0 AND quota_after >= 0)
);
CREATE INDEX idx_log_round ON bid_log (run_id, batch, grad_no, vol_no, plan_id);
CREATE INDEX idx_log_stu   ON bid_log (run_id, student_id, batch);

-- ---------------------------------------------------------------- 10 transfer_log
CREATE TABLE transfer_log (
  run_id       INTEGER NOT NULL,
  from_plan_id INTEGER NOT NULL,
  to_plan_id   INTEGER NOT NULL,
  school_id    TEXT NOT NULL,
  from_remain  INTEGER NOT NULL,
  amount       INTEGER NOT NULL,
  seq_no       INTEGER NOT NULL,
  created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  -- 幂等键：同一来源对同一目标只能转一次
  PRIMARY KEY (run_id, from_plan_id, to_plan_id),
  CONSTRAINT fk_tr_run    FOREIGN KEY (run_id)       REFERENCES sim_run (run_id),
  CONSTRAINT fk_tr_from   FOREIGN KEY (from_plan_id) REFERENCES plan (plan_id),
  CONSTRAINT fk_tr_to     FOREIGN KEY (to_plan_id)   REFERENCES plan (plan_id),
  CONSTRAINT fk_tr_school FOREIGN KEY (school_id)    REFERENCES school (school_id),
  CONSTRAINT ck_tr_amount CHECK (amount > 0),
  CONSTRAINT ck_tr_self   CHECK (from_plan_id <> to_plan_id)
);
CREATE INDEX idx_tr_school ON transfer_log (run_id, school_id);
CREATE INDEX idx_tr_target ON transfer_log (run_id, to_plan_id);

-- ================================================================ 视图
-- 统计不落汇总表，全部现算，保证 C5「汇总=明细」不会被脏汇总破坏。

DROP VIEW IF EXISTS v_plan_quota;
CREATE VIEW v_plan_quota AS
SELECT p.plan_id, p.year, p.ver, p.school_id, p.batch, p.category, p.junior_id,
       p.init_quota,
       IFNULL(t.tin, 0)                                    AS transfer_in,
       p.init_quota + IFNULL(t.tin, 0)                     AS eff_quota,
       IFNULL(a.cnt, 0)                                    AS admitted,
       p.init_quota + IFNULL(t.tin, 0) - IFNULL(a.cnt, 0)  AS remain,
       ROUND(IFNULL(a.cnt,0) * 1.0 / NULLIF(p.init_quota + IFNULL(t.tin,0), 0), 4) AS rate
FROM plan p
LEFT JOIN (SELECT to_plan_id, SUM(amount) AS tin FROM transfer_log GROUP BY to_plan_id) t
       ON t.to_plan_id = p.plan_id
LEFT JOIN (SELECT plan_id, COUNT(*) AS cnt FROM admission GROUP BY plan_id) a
       ON a.plan_id = p.plan_id;

DROP VIEW IF EXISTS v_bid_detail;
CREATE VIEW v_bid_detail AS
SELECT ad.run_id, ad.student_id, s.name AS student_name, st.school_name AS junior_name,
       ad.batch, ad.grad_no, ad.vol_no, ad.plan_id, p.school_id, sc.school_name,
       p.category, p.junior_id, ad.seq_no, ad.total_score, ad.tie_no
FROM admission ad
JOIN plan    p  ON p.plan_id = ad.plan_id
JOIN student s  ON s.student_id = ad.student_id
JOIN school  sc ON sc.school_id = p.school_id
JOIN school  st ON st.school_id = s.junior_id;

DROP VIEW IF EXISTS v_result_summary;
CREATE VIEW v_result_summary AS
WITH q AS (
  SELECT p.plan_id, p.year, p.ver, p.school_id, p.batch,
         p.init_quota + IFNULL(t.tin,0) AS eff_quota,
         IFNULL(a.cnt,0)               AS admitted,
         p.init_quota + IFNULL(t.tin,0) - IFNULL(a.cnt,0) AS remain
  FROM plan p
  LEFT JOIN (SELECT to_plan_id, SUM(amount) AS tin FROM transfer_log GROUP BY to_plan_id) t
         ON t.to_plan_id = p.plan_id
  LEFT JOIN (SELECT plan_id, COUNT(*) AS cnt FROM admission GROUP BY plan_id) a
         ON a.plan_id = p.plan_id
), r AS (
  -- 末位考生：同一（学校，批次）内按实际投档录取日志最后写入的一条录取，
  -- 不再用 plan_id DESC, seq_no DESC 冒充实际录取顺序；考生与分数取自同一行。
  SELECT p.school_id, p.batch, ad.student_id, ad.total_score,
         ROW_NUMBER() OVER (
           PARTITION BY p.school_id, p.batch
           ORDER BY IFNULL((
             SELECT MAX(l.log_id) FROM bid_log l
              WHERE l.run_id = ad.run_id AND l.plan_id = ad.plan_id
                AND l.student_id = ad.student_id AND l.action = 'ADMIT'
           ), 0) DESC, ad.plan_id DESC, ad.seq_no DESC
         ) AS rn
  FROM admission ad
  JOIN plan p ON p.plan_id = ad.plan_id
), g AS (
  SELECT p.school_id, p.batch, MIN(ad.total_score) AS min_score
  FROM admission ad
  JOIN plan p ON p.plan_id = ad.plan_id
  GROUP BY p.school_id, p.batch
)
SELECT q.year, q.ver, q.school_id, q.batch,
       COUNT(*)          AS plan_cnt,
       SUM(q.eff_quota)  AS eff_quota,
       SUM(q.admitted)   AS admitted,
       SUM(q.remain)     AS remain,
       MIN(g.min_score)  AS min_score,
       MAX(CASE WHEN r.rn = 1 THEN r.student_id END)  AS last_student,
       MAX(CASE WHEN r.rn = 1 THEN r.total_score END) AS last_score
FROM q
LEFT JOIN g ON g.school_id = q.school_id AND g.batch = q.batch
LEFT JOIN r ON r.school_id = q.school_id AND r.batch = q.batch AND r.rn = 1
GROUP BY q.year, q.ver, q.school_id, q.batch;
