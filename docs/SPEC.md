# 二手货架横梁配载接口与数据说明

二手设备库管查询仓储二手货架补梁申领单时，使用 `POST /api/select-beam`。可以在调用之前查看 `GET /healthz` 和 `GET /routes`。

## 查询契约

```json
{
  "at": 1796176800,
  "request": "replay-normal",
  "query": "找 蓝仓梁",
  "facts": {
    "step_mm": 50,
    "holes": 3,
    "clearance_mm": 78,
    "load_kg": 720.0,
    "maker": "wellrack",
    "min_condition": 85
  },
  "limit": 6
}
```

`request` 是同一身份下的幂等键。`at` 使用 UTC Unix 秒，省略时取当前时间。`limit` 范围为 1 至 20。已验证身份可通过 `follows` 指向自己的上一条请求，查询词「还有呢」会沿用原问题，并读取当前词典、目录与授权。相同请求键不能用于不同的输入。批量查询发送到 `POST /api/select-beam/batch`，请求体为 `{"queries":[...]}`，最多 24 条，整批使用同一个发布版号。

| 请求字段 | JSON 类型 | 示例 |
|---|---|---|
| `step_mm` | 整数 | `50` |
| `holes` | 整数 | `3` |
| `clearance_mm` | 整数 | `78` |
| `load_kg` | 数值 | `720.0` |
| `maker` | 字符串 | `"wellrack"` |
| `min_condition` | 整数 | `85` |

查询也接受 ` 孔数=值`，可直接提供 `holes`。同一字段在两处给值时必须一致。

## 写入和发布

| 路由 | 关键字段 | 处理 |
|---|---|---|
| `POST /api/import` | `batch`, `rows` | 暂存待发布记录，返回通过数与隔离行。 |
| `POST /api/publish` | `expected`, `batch` 或 `aliases` | 对发布头做版本比较，生成新快照。 |
| `POST /api/rollback` | `expected`, `target` | 保留持续撤回标记与缩小后的授权范围。 |
| `POST /api/signals` | `event`, `target`, `kind`, `revision`, `at`, `data` | 按目标修订号写入实时事件，重试使用原事件键。 |
| `GET /api/state` | 操作员身份 | 查看版本历史和近期响应汇总。 |

发布响应的 `impact` 下用 `gauge_classes` 展示本版业务目录。运行状态的 `traffic.rated_beams` 汇总近期查询中实际出具的结果和拒绝原因。

来源行具有 `key`、`revision`、`label`、`body`、`market`、`group`、`opens`、`closes`、`audience`、`tags` 和领域专用的 `fields`。词典条目包括 `term`、`target`、`locale`、`from`、`until` 与 `priority`。增量撤单只提交 `key`、`revision` 和 `withdraw: true`。时间窗口采用左闭右开。

## 巡检读数

`POST /api/signals` 以 `kind=reading`、`data.schema=beam-inspection` 写入巡检读数，`data` 还须包含 `corrosion_pct`（锈蚀面积比 0–100）与 `bending_mm`（弯曲挠度 0–500）。读数按目标修订号生效：目录改版换上翻修梁（新修订号）、撤单禁售或停用之后，旧读数自动失效，倒排召回与放行都按当前状态改判。

缺陷越重，成色与折减承载越低：每 1% 锈蚀扣 0.6 成色点，每 1mm 弯曲扣 2.5 成色点，权重与半衰期见 `configs/catalog.json` 的 `inspection` 节。读数影响按半衰期 45 天随年龄衰减，巡检越旧，对承载判断的影响越小。

锈蚀和弯曲只有一次读数时，服务按保守口径处理：成色或折减承载不达标的梁以 `INSPECTION_UNCONFIRMED` 排除，等复测不会放行已经变形的梁；但未确认的读数不改变排位分值，避免单次读数造成排位波动。两次及以上读数确认后，扣减同时计入成色判定与排位。折减后承载达不到 `load_kg` 的梁不得入选。

返回行 `details.inspection` 给出 `readings`、`confirmed`、`condition_effective`、`penalty_points` 与 `governing_reading_age_s`；`supported_kg` 等数值按保守口径出具。

## 检索与响应

本服务使用 `稀疏 TF-IDF 余弦` 文本检索和 `character` 辅助路径。每路先确定名次，再加总 `1 / (28 + rank)`。无权限和已停用记录不进入倒排集合。授权变动以当前时间和请求时间中较晚的时间核验，特征观测仍读取请求时点。每个返回结果附业务判定理由、来源和对象修订号。`metrics.considered` 等于 `eligible + withheld`，`rendered` 受结果数量上限约束。

`status=insufficient_evidence` 表示没有可返回的业务结果。常见请求错误包括 `OBJECT_REQUIRED`、`REQUEST_ID_CONFLICT`、`EDITION_ADVANCED`。写请求和读取发布状态要求配置的操作员令牌，匿名查询只能使用读者权限，不能承接其他查询的会话上下文。
