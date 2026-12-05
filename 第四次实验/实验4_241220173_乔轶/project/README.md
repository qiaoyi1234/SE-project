# 校园二手交易系统 实验四

基于实验三的 Python 标准库 Web 应用，保留账号权限、商品审核和检索、预约订单、信用风控、消息、审计和统计功能。

## 运行

Python 3.12 或以上，默认使用 SQLite，无需安装第三方运行依赖。Windows 双击本目录 `run.cmd`；或在本目录运行 `python -m market --port 8084 --seed-demo`，打开 http://127.0.0.1:8084。

演示账号 admin、seller、buyer，密码 Demo12345。数据默认保存在 data；首次使用 --seed-demo 创建演示数据。正常结束可在服务窗口按 Ctrl+C。MySQL 可选支持仍保留，可安装 requirements-mysql.txt 后通过 --database 指定连接。

## 实验四修复

- account.py：邀请码使用 UTF-8 字节恒定时间比较，CSRF 拒绝非 ASCII 输入。
- http.py、common.py、search.py、audit.py：资源 ID 和最终 SQL OFFSET 均校验数据库整数范围。
- request_validation.py：JSON 嵌套上限 64，处理编码、语法及递归错误。

实验记录、额外测试和报告位于上级目录。lab_mutants 是隔离的主动植入样例，正常启动不会导入。完整依赖固定于 requirements-lock.txt，简明工具列表在 requirements-lab.txt。

## 构建

运行 `python tools/build.py` 生成 dist/campus-market.pyz，再运行 `python dist/campus-market.pyz --port 8084 --seed-demo`。构建只包含 market 包，不包含植入样例和测试。
