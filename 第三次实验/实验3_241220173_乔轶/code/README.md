# 拾光集：校园二手交易系统

实验三本地实现。需要 Python 3.12 或更新版本；默认模式仅依赖 Python 标准库。

## 启动

在本目录双击 `run.cmd`，或在 PowerShell 执行：

```powershell
python -m market --port 8081 --seed-demo
```

浏览器打开 <http://127.0.0.1:8081>。演示账号 `buyer`、`seller`、`admin`，密码均为 `Demo12345`。
演示数据只在数据库中没有商品时创建，不会覆盖现有数据或重置密码。
默认数据库与图片位于本目录 `data/`，重启保留；请勿将运行数据和真实账号提交到仓库。

买家可注册、搜索、预约、取消预约、下单、取消下单、确认线下交付、举报、查询消息和记录。
卖家可创建与编辑商品、上传图片、提交审核、调价、下架、确认预约与交付。
管理员可审核商品、核实举报、依据违规事实下架或逻辑删除商品/预约、审批解封、查询统计与审计。
管理员注册需要启动前配置 `MARKET_ADMIN_INVITE`，买家、卖家注册不需要邀请码。

## 典型操作

1. 卖家登录，点击“发布闲置”，填写名称、分类、价格和描述，保存后在商品详情中提交审核。
2. 管理员登录，在“商品审核”打开商品并通过审核，或填写理由驳回。
3. 买家搜索商品，打开详情并预约。卖家到“预约确认”确认该预约。
4. 买家在“交易订单”下单；线下交付后由交易双方之一确认完成。
5. 交易有效期间可查看对方联系方式；取消、超时、作废或完成后权限立即回收。

默认确认和下单时限均为 24 小时，后台每 30 秒分批处理超时任务；测试可缩短：

```powershell
python -m market --port 8082 --seed-demo --data-dir data-timeout --deadline-seconds 10 --scan-seconds 1
```

## 构建与检查

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe tools/verify.py
node --check market/web/app.js
```

`tools/verify.py` 依次执行语法编译、Ruff 风格检查、格式检查、全部回归测试、源码计数与 zipapp 构建。
`tools/count_source.py` 只统计 `market/*.py`，排除注释、空行、文档字符串，不包含测试、构建脚本、HTML、CSS、JavaScript。
SQL 建表字符串属于实现代码。即便另行排除 SQL，业务 Python 代码仍超过实验要求的 1500 行。
前端为手写 HTML/CSS/JavaScript，没有 GUI 工具自动生成代码。

构建输出为 `dist/campus-market.pyz`，对应 `manifest.json` 记录 SHA-256；可独立运行：

```powershell
python dist/campus-market.pyz --port 8081 --seed-demo --data-dir data
```

该文件是 Python zipapp，需要 Python 解释器。标准库 `compileall` 负责字节码编译检查，`zipapp` 负责构建打包。

## MySQL 8.0

SQLite 是直接启动模式；MySQL 8.0 是实验一非功能需求对应的数据库模式。
先在专用 MySQL 实例创建空数据库及仅限该库的账号，字符集为 `utf8mb4`、排序规则为 `utf8mb4_bin`。
应用初始化会创建表、索引、外键与审计触发器，因此初始化账号需要相应权限。

```sql
CREATE DATABASE campus_market CHARACTER SET utf8mb4 COLLATE utf8mb4_bin;
CREATE USER 'market'@'localhost' IDENTIFIED BY '自行设置的密码';
GRANT ALL PRIVILEGES ON campus_market.* TO 'market'@'localhost';
```

```powershell
python -m pip install -r requirements-mysql.txt
$env:MARKET_DATABASE = 'mysql://market:URL编码后的密码@127.0.0.1:3306/campus_market'
python -m market --port 8081 --seed-demo
```

若服务器要求 `caching_sha2_password` 的完整 RSA 认证，可安装 `PyMySQL[rsa]`。
密码中的 `@`、`:`、`/` 等特殊字符需要 URL 编码。连接配置通过环境变量传入，不写入版本库。
通过 HTTPS 反向代理部署时启用 `--secure-cookie`。

测试数据库名必须以 `_test` 结尾；基准测试库名必须以 `_bench` 结尾，使用专门空库：

```powershell
$env:MARKET_TEST_DATABASE = 'mysql://测试账号:密码@127.0.0.1:3306/campus_market_test'
python -m unittest discover -v
$env:MARKET_BENCH_DATABASE = 'mysql://测试账号:密码@127.0.0.1:3306/campus_market_bench'
python -m tools.benchmark --output benchmark.json
```

基准脚本建立 100 个卖家、每人 100 件已发布商品，通过 20 个并发客户端执行 100 次真实 HTTP 查询；
再执行 200 轮“预约→取消预约→预约→卖家确认→取消下单”，共 1000 次业务请求，完整记录每次结果。
每轮使用不同买家，防止测试中累计五次违约后的预期封禁干扰稳定性统计。
重新跑基准时使用新的空数据库；不自动清理、删除历史交易与审计记录。

## 源码与设计

| 模块 | 实现 |
| --- | --- |
| M0 公共层与端口 | `common.py`、`database.py`、`states.py` |
| M1 账号与权限 | `account.py` |
| M2 商品管理 | `catalog.py` |
| M3 商品检索 | `search.py` |
| M4 预约与交易 | `trade.py`、`application.py` 中的 TimeoutJob |
| M5 信用与风控 | `credit.py` |
| M6 通知 | `notify.py` |
| M7 审计与统计 | `audit.py` |
| 接入与界面 | `http.py`、`web/` |

所有模块由 `application.py` 组装。写操作使用同一 UnitOfWork，跨模块商品下架采用同步事件。
商品状态机包含实验二的 15 条允许转换，其他转换由守卫拒绝；数据库 CAS 与预约生成列唯一索引防止并发双预约。
SQL 全部绑定外部参数；服务端会话、CSRF 和角色/归属校验同时保护接口，前端隐藏按钮不承担鉴权职责。

实验二设计基线保存在上级 `UML/实验二设计基线/`，当前实现类图与状态补充位于上级 `UML/`。
主要实现调整：

- 使用 Python 标准库 HTTP 服务和原生 JavaScript，替代 Spring Boot / Vue 构建链；保留七个业务模块和端口、事件、守卫结构。
- 用户以 Actor + role 表达，持久化实体由仓储字典映射；未照搬 User 的角色继承层次。
- 使用带独立随机盐的 PBKDF2-HMAC-SHA256，替代设计中的 BCrypt；数据库和响应均不存明文密码。
- 为已确认预约增加 `closed` 字段；订单结束时释放 `active_key`，保留历史确认状态，允许商品再次预约。
- 按 REQ-026 补上订单待下单/已下单状态下的主动取消；按 REQ-028，删除商品时未完成订单取消，普通下架时订单作废。
- 消息与业务同事务持久化，界面每 15 秒轮询未读数，未使用 SSE 或第三方推送。
- SQLite 使用 WAL 与 `BEGIN IMMEDIATE`；MySQL 使用真实外键、生成列唯一索引、CAS 和信用聚合行锁。
- MySQL 连接池最多 32 个连接，启动时建立 20 个连接；事务结束后归还，避免每次请求重复握手和首批并发时集中建立连接。
- 数据不自动清理，账号、订单长期保存，举报与审计至少保留一年。

## 本地验证材料与边界

实际运行日志、逐次性能样本、源码计数、构建清单和浏览器截图保存在实验三目录的 `验证记录/`。
自动化测试覆盖状态机、并发竞争、事务回滚、登录锁定、权限、联系方式回收、封禁、举报、超时、级联与统计。
机器实测不替代实验一约定的 4 核 / 8 GB 环境验收；真人新用户“三分钟搜索到预约”需要另行组织测试。
REQ-007、014、015 已在实验一拒绝，未增加管理员调整排序、身份审核或取消下单审核。
系统不接入支付、物流与第三方登录。

## 实验提交准备

本目录只提供软件与开发文档，不代写实验报告。实验 PDF 明确规定实验报告不得使用大模型辅助。
实验三源码沿用实验一、实验二的 Git 仓库管理；验证记录中的仓库状态是本地验证完成时的快照。
采用源码前需逐行阅读与检查，自行完成实验报告、Git 远程管理展示，再按规定放入 `实验报告.pdf` 并打包提交课程平台。

实现参考：

- [Python zipapp 官方文档](https://docs.python.org/3/library/zipapp.html)
- [MySQL 8.0 数据目录初始化官方文档](https://dev.mysql.com/doc/refman/8.0/en/data-directory-initialization.html)
