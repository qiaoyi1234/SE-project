# 报告编辑与更新

`实验报告_可编辑.html` 可直接在浏览器查看，修改内容后可自行打印为 PDF。正式 PDF 位于提交根目录。

`render_report.py` 从 test/records 及 analyze 的实际结果构建报告，使用 Windows 系统的宋体和微软雅黑字体。重新生成需要 Python 的 reportlab；本次使用 Codex 捆绑运行环境运行该脚本。报告脚本不是普通应用运行所需的依赖。

重新运行实验后，可先用 `collect_results.py` 更新 TP/FP 对比，再执行 `render_report.py`，并渲染检查所有 PDF 页面。脚本中记录的用例总数和覆盖率断言会阻止把失败结果误写为成功。

当前报告已包含用户定稿的大模型辅助心得、至少五模块集成测试的明确说明，以及真实 GitHub Actions 成功摘要和全部步骤截图。CI 证据对应 test/ci_status.json 的测试提交；之后若仅提交报告和材料整理，不改变该次软件验证的结果。
