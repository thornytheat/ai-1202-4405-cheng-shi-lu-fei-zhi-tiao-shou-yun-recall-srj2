> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 城市绿废枝条收运召回

园林收运调度员提交修枝废料上门收运预约，服务返回符合装车规则的绿废清运车次。每条建议带有效版本、检索来源和观测状态。枝条直径、夹杂树根和装斗方式导向不同车次。

## 本地运行

```sh
export PYTHONPATH=src
python3 -m branchhaul demo
python3 -m branchhaul demo --dirty
python3 -m unittest
pytest -q
```

`demo --dirty` 使用独立的临时库，先查询登记册，再签发含错误行的增量、变更限制与观测值，最后展示变化前后的结果与拒绝原因。

## 查询与发布

```sh
python3 -m branchhaul seed
python3 -m branchhaul haul '树枝上门' --request-id local-example
python3 -m branchhaul booking --input booking.json
python3 -m branchhaul booking <booking_id>
python3 -m branchhaul versions
python3 -m branchhaul serve --seed
```

`--input` 可以读取由 `working_register.json` 的 `query` 对象另存的请求。`load` 接收登记、签发、恢复、词典、限制和观测 JSON。

## Compose

```sh
docker compose up --build -d
curl -fsS http://127.0.0.1:18204/healthz
curl -fsS http://127.0.0.1:18204/routes
docker compose exec app python3 -m branchhaul demo --dirty
docker compose exec app python3 -m unittest
docker compose down
```

使用 `POST /api/haul` 提交查询，`GET /api/haul/receipt?request_id=…` 回读判断，`POST /api/haul/feedback` 记反馈。调度员选定车次与装车时段后，用 `POST /api/haul/booking` 按公斤确认占车，`GET /api/haul/booking?booking_id=…` 回读已占量与车辆余量。变更接口需要 `SEARCH_OPERATOR_KEY`。通过 `SEARCH_READER_KEYS` 配置可读取授权条目的身份。两项均由环境注入。查询与管理的字段字典见 [接口与运行数据](docs/SPEC.md)。
