#!/bin/sh
# 初始化顺序按说明书：init_db.py → seed.py → uvicorn。
# 已有运行库时跳过初始化，避免每次重启覆盖数据；要重建请删 data/zk_sim.db。
set -e

if [ ! -f /app/data/zk_sim.db ]; then
  echo "[init] 未找到 /app/data/zk_sim.db，执行 init_db.py + seed.py"
  python /app/scripts/init_db.py
  python /app/scripts/seed.py
else
  echo "[init] 运行库已存在，跳过初始化"
fi

exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers