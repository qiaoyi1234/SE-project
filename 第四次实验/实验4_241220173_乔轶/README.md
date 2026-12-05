# 实验四 软件分析、测试与修复

学生：241220173 乔轶。

这是实验三项目的独立实验四副本，位于现有 SE-project 大仓库中，没有新建嵌套仓库；实验四已推送至原远程仓库。

## 本地查看

- 打开根目录 `实验报告.pdf`，可编辑 HTML 在 `report/实验报告_可编辑.html`。
- 双击 `project/run.cmd`，在浏览器打开 http://127.0.0.1:8084。
- 演示账号 `admin`、`seller`、`buyer`，密码均为 `Demo12345`。
- 普通运行只需 Python 3.12 或更高版本，不需要安装分析工具。
- `analyze` 中保留三种工具的原始结果、核验 TP/FP、基线快照与哈希；`test` 中保留用例、覆盖率、日志、模糊输入与退出码。

## 复现所有实验

双击 `一键验证.cmd` 使用现有实验四环境。若环境不存在，脚本会在提交目录内建立独立环境并安装固定版本工具。也可以在本目录执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r project/requirements-lock.txt
.\.venv\Scripts\python.exe test/run_lab.py --stage all
```

分析阶段中 Bandit 和未修复契约的非零退出码是预期检测结果；复现脚本会区分预期结果与执行错误。正常应用不导入 `lab_mutants`，其中的 shell 植入函数只扫描、不执行。

## 当前结果与剩余步骤

最终 pytest：85 项测试通过，另 11 个子测试通过；JUnit 汇总含子测试为96，独立 testcase 元素为85。JSON 子功能 23 条边界用例，语句 29/29、分支 16/16，均 100%。三类原有缺陷已修复；五项植入样例有修复对照；三份 TP/FP 分析均有原始证据。

CI 生效文件在现有大仓库根目录 `.github/workflows/ci.yml`，本项目中的同路径是材料副本。已在 GitHub Actions 完成真实 push 运行，全部步骤成功且零告警。报告已加入同一运行的触发摘要和步骤截图，链接与原始 API 数据保存在 test/ci_status.json 和 test/records/ci。提交压缩包按手册保留报告、project、analyze、test 四项，由学生上传 cslab-cms。
