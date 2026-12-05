# 大模型代码审查任务记录

使用方式：Codex 当前会话直接读取关键源码并开展审查；未另行调用外部模型 API。本文件整理本轮任务说明及结果，不冒充完整聊天导出，也不声明另一个不可核实的模型版本。

## 审查提示与约束

审查校园二手交易系统的 Python 服务端。以实验三提交 2c4e8d2 为基线，重点检查账号注册与会话验证、HTTP JSON 边界、SQL 参数范围、商品状态与权限守卫。输入包括 account.py、http.py、common.py、database.py、search.py、audit.py、catalog.py、credit.py、states.py，以及 trade.py 的期限守卫；同时检查 lab_mutants/rules.py 中的两处植入逻辑。

请给出可定位到源码的候选缺陷，说明触发输入、异常类型、影响和修复方案；区分真实缺陷、主动植入缺陷及尚未验证的推测。参数化 SQL 不应仅因动态拼接内部标识符就认定为 SQL 注入。工具发现必须通过回归测试或反例复现，不得声称整体程序已经形式化证明。每个工具至多选择五项报告作人工核验。

## 模型提出并经运行核验的五项报告

1. D1：account.py 使用 hmac.compare_digest 比较 str，非 ASCII 邀请码与 CSRF 字符串会抛 TypeError。应将邀请码统一转 UTF-8 字节，CSRF 作为服务端生成的 ASCII token 验证后再比较。
2. D2：http.py 的路径 ID 使用 int()，未沿用 integer() 的 BIGINT 范围校验；search.py/audit.py 虽限制 page 和 size，各操作数合法时乘积 OFFSET 仍可能超过 SQLite signed INTEGER 上界。应校验 ID 及最终偏移。
3. D3：http.py 直接 json.loads 后仅捕获 ValueError/UnicodeDecodeError。极深 JSON 可触发 RecursionError，进入统一 500 分支。应在解码前限制嵌套，并将残余递归异常转换为业务错误。实际可复现深度由 Python 实现和调用栈决定，不假定固定阈值。
4. M4：植入的 deadline_open 使用 <=，导致截止时刻仍被允许；生产原规则应为 now < deadline。
5. M5：植入的 can_edit 将卖家身份和所有者条件写成 or，任一条件即可放行；应同时满足两项。

## 检查与判断

D1-D3 使用同一组真实 HTTP 请求比较基线与修复版；Hypothesis 单独寻找并缩减三类失败输入。M4/M5 使用直接反例与 CrossHair 符号反例交叉核验。该五项均为真实报告，false_positive.json 保留空对象；这一结果只代表这五项人工选择报告，不表示模型总体误报率为零。未评估模型对其余植入样例的检出率。

## 使用过程与心得

本次用模型辅助梳理实验要求、审查代码、构造测试与契约、解释分析结果、定位修复和整理报告。模型的初步推断需要以运行结果修正，例如最初选择的 JSON 嵌套深度在当前 Python 3.12.6 下并未触发递归异常，随后扩大输入深度，通过实际异常及缩减结果确定反例。没有把第一次建议直接当成实验结论；只有保存了可复现证据的内容才进入正式统计。GitHub Actions 在推送前无法产生云端成功记录，因此报告保留真实的待完成状态。
