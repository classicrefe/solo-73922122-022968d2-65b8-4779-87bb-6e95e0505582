# 冰壶单局移除复核 API（FastAPI + SQLite）

裁判对一局已记分的冰壶进行复核：一枚壶被判出局，需要核对移除它之后能否沿用原分。
服务保存该局的原比分与营垒内各壶到圆心距离的**整数毫米闭区间**，基于约束求解给出
可重现原分的测距、移除争议壶后的所有可能比分、改分见证距离，以及确认/退回结论。

## 计分规则（按题目口径）

- 每枚壶的真实距离是其闭区间 `[lower_mm, upper_mm]` 内的某个整数（毫米）。
- 双方都有壶时：得分队只数**严格比对方最近壶更近**的壶；两队最近壶**等距记 0:0**。
- 只有一队有壶：该队数**全部**壶。
- 双方无壶：0:0。
- 录入时必须**至少存在一组距离能重现原比分**，否则整单退回（HTTP 422）。

## 求解思路

- 某队得 k 分等价于：存在阈值 t（负方最近壶距离），胜方恰有 k 枚壶可取 `<t`、
  其余壶可取 `>=t`，且负方有壶能取 `==t`。所有可行性谓词只在区间端点及端点 +1
  处改变真假，因此枚举这些关键整数即可**完备**判定，并顺带构造一组见证距离。
- 0:0 平局：枚举等距值 t，要求每队至少一枚壶的区间覆盖 t，且没有壶被迫 `<t`。
- **移除复核（修复后口径）**：只遍历**能重现原比分的完整整数毫米测距**（含争议壶），
  每组测距里仅删除争议壶、其余壶距离原样保留，再收集删除后比分的全部取值。
  完整赋值的结构只有“等距平局 T(t)”与“阈值取胜 W(t, 角色子集)”两类：结构参数 t
  只取区间端点及端点 +1，角色只是壶集合的子集（每局壶数 ≤ 8）。枚举量为
  O(2^n) 级、与区间毫米跨度**完全无关**；每个结构在剩余壶上对 O(n) 个候选比分
  各做一次端点级可行性判定，并构造一组含争议壶的完整见证距离（保留全部壶复算
  原分、删去争议壶复算所报新分）。
- 旧实现的缺陷：曾在“删除争议壶后的剩余壶”上自由枚举可达比分，于是当测距区间
  重叠时，会把**完整壶局下根本无法重现原分**的赋值（例如两队最近壶等距）误计为
  移除后的改分可能，导致拿掉一枚不影响原分的壶也被拒绝确认。

该引擎用 `scripts/bruteforce_check.py` 做了 2500 组随机区间 × 全部可重现原比分的
笛卡尔积穷举对照（移除语义按“完整赋值删壶”穷举，另加 10 个定向边界用例），零分歧。

## 测距版本与确认流程

- 每次 `PATCH` 更正测距都会令 `measurement_version` +1；更正后若原分不再可重现，
  更正本身被 422 退回，版本不变。
- 更正发生时，所有挂起（PENDING）的旧版移除请求自动标记为 `STALE`。
- 对 STALE/旧版请求调用确认接口会 409 退回；`GET` 旧请求时返回旧版结论快照
  `conclusion`，并在 `latest_conclusion` 中给出当前版本的新结论。
- 只有移除争议壶后的**全部可能比分都等于原分**（`confirmation_allowed=true`）
  才能确认移除；存在任何改分可能时确认被拒（状态置 `REJECTED`），响应中带一组
  能改分的具体距离 `change_witness` 供裁判复核。见证距离包含**全部壶（含争议壶）**：
  保留全部壶可复算原比分，仅删争议壶、其余距离照用即复算所报新分。
- 修复前已入库、但测距版本仍与现行一致的 PENDING 请求，其历史快照可能是旧引擎
  的错误结论：`GET` 查询与 `confirm` 确认都会用修正后的引擎重新核算；查询时并把
  修正结论持久化回该 PENDING 请求。已结案（CONFIRMED/REJECTED/STALE）请求的状态
  与历史快照保持不变。

## 启动（Docker Compose）

```bash
docker compose up -d --build
# 数据库落在命名卷 curling-data 的 /data/curling.db
curl http://localhost:8000/health
# 交互式文档：http://localhost:8000/docs
```

停止：`docker compose down`（加 `-v` 同时删除数据卷）。

## 接口一览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/ends` | 录入一局；原分无法重现则 422 整单退回 |
| GET | `/ends/{id}` | 查该局、当前测距版本与一组重现原分的距离 |
| PATCH | `/ends/{id}/measurements` | 更正测距并升版本，旧版挂起请求退回 |
| POST | `/ends/{id}/removal-reviews` | 对争议壶提交移除复核 |
| GET | `/removal-reviews/{id}` | 查询请求；版本过期时附 `latest_conclusion` |
| POST | `/removal-reviews/{id}/confirm` | 确认移除（全等于原分才放行） |
| GET | `/health` | 健康检查 |

## 演示请求

```bash
docker compose up -d --build
./scripts/demo_requests.sh          # curl + jq 版（jq 缺失时输出原始 JSON）
# 或纯标准库版：
python3 -I scripts/demo.py
```

演示覆盖：录入与查分、422 整单退回、远壶移除后确认（CONFIRMED）、
得分壶移除的改分见证与拒绝（REJECTED）、**重叠区间下移除无关节点不再误报改分**、
测距更正后旧请求 STALE 退回与新结论查询。

## 本地开发与测试

```bash
python3 -m pip install -r requirements.txt httpx pytest
python3 -m pytest tests/                      # 17 个端到端用例
python3 -I scripts/bruteforce_check.py        # 引擎暴力穷举对照
```

## 目录结构

```
app/
  config.py       环境变量与数据目录
  database.py     SQLAlchemy 模型（ends / stones / reviews）
  scoring.py      纯函数计分引擎与区间约束求解
  schemas.py      Pydantic 入参/出参与校验（壶数 ≤ 8、区间合法等）
  services.py     业务编排、版本控制、复核状态机
  main.py         FastAPI 路由
scripts/          演示请求与穷举校验
tests/            pytest 端到端测试
Dockerfile, docker-compose.yml
```

## 已知边界 / 约定

- 距离按题意为非负整数毫米；每局营垒内壶数上限 8，壶编号局内唯一。
- 同一争议壶只允许有一个 PENDING 请求（重复提交 409），历史请求保留可查。
- 复核只评估“移除一枚壶”后的比分，不修改该局壶清单本身。
