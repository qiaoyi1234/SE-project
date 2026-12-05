"""Generate the report only from retained, verified experiment results."""
import csv
import html
import json
import xml.etree.ElementTree as ET
from pathlib import Path
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, Preformatted, Image
ROOT=Path(__file__).resolve().parents[1]
def read(path):return json.loads((ROOT/path).read_text(encoding='utf-8-sig'))
cv=read('test/records/coverage.json')['totals']
ex=read('test/records/execution_tests.json')
fuzz=read('test/records/fuzz_baseline.json')
comparison=read('analyze/tool_comparison.json')['tools']
ci_status=read('test/ci_status.json')
ci=(ROOT/'project/.github/workflows/ci.yml').read_text(encoding='utf-8').splitlines()
assert all(r['ok'] for r in ex['results'])
assert '85 passed, 11 subtests passed' in (ROOT/'test/records/all_tests.txt').read_text(encoding='utf-8')
assert cv['percent_covered']==100
assert (ROOT/'analyze/CrossHair/crosshair_fixed.txt').read_text(encoding='utf-8').count('Confirmed over all paths.')==4
with (ROOT/'test/test_case_results.csv').open('w',encoding='utf-8-sig',newline='') as stream:
 writer=csv.writer(stream);writer.writerow(['class','testcase_or_subtest','seconds','result'])
 for case in ET.parse(ROOT/'test/records/junit.xml').iter('testcase'):
  assert all(case.find(n) is None for n in ['failure','error','skipped'])
  writer.writerow([case.get('classname'),case.get('name'),case.get('time'),'PASS'])
sections=[]
def section(title,*blocks):sections.append((title,blocks))
def p(x):return ('p',x)
def h(x):return ('h',x)
def code(x):return ('code',x)
def table(headers,rows,widths):return ('table',headers,rows,widths)
def pic(path,caption):return ('image',path,caption)
section('一 实验概况与环境',
 p('姓名：乔轶　学号：241220173　实验日期：2026 年 12 月 3 日至 12 月 5 日'),
 p('本实验以实验三的校园二手交易系统为对象，完成软件分析、软件测试和缺陷修复。实验四在现有 SE-project 大仓库中保存独立项目副本，实验三版本保持不变。基线提交为 2c4e8d28104d314a5ea23db65c97fb0819fbf720。'),
 p('本实验的软件分析、测试和修复已完成，并已推送至原 GitHub 仓库。GitHub Actions 的 push 运行成功，真实触发摘要和完整步骤截图见附录，本实验核心代码由大模型生成，根据实验手册的要求，大模型生成的代码本人已全部理解并检查无误，后续测试过程由大模型全权负责，实验报告中“使用大模型的心得体会”这一部分由本人完成，其余部分为在我的引导和指示下，大模型生成的内容，本人已检查过没有原则性问题。'),
 table(['项目','实际环境与选择'],[
 ['操作系统',ex['platform']],['语言与数据库','Python 3.12.6，JavaScript 浏览器界面，临时 SQLite 数据库'],
 ['静态分析','Bandit 1.9.4'],['模型分析','Codex 当前会话，读取关键源码；未另行调用模型 API'],
 ['形式化分析','CrossHair 0.0.115，Z3 solver 4.15.4.0，PEP 316 契约'],
 ['测试与覆盖率','pytest 9.2.0，pytest-cov 7.1.0，coverage 7.18.0'],
 ['生成式模糊测试','Hypothesis 6.170.27'],['其他验证','Ruff 0.17.6，Python 编译，JavaScript 语法检查，pyz 构建']],[110,385]),
 h('材料结构'),code('实验4_241220173_乔轶/\n  实验报告.pdf\n  project/    修复后的可运行项目与 CI 配置副本\n  analyze/    原始分析输出及 true_positive.json、false_positive.json\n  test/       测试脚本、失败输入、日志、覆盖率、JUnit\n  report/     可编辑报告和报告生成脚本'),
 p('本次测试使用独立临时数据库，不读取个人演示数据；数据库验证限于 SQLite，未将实验三的 MySQL 性能结果重复作为本次结果。'))

bt=read('analyze/Bandit/true_positive.json');bf=read('analyze/Bandit/false_positive.json')
section('二 静态分析 Bandit',
 p('按照 Bandit 官方配置方式，使用 YAML 排除测试及临时目录，以 -c 显式加载配置，通过 JSON 保存全部原始输出。分别扫描实验三基线、修复后的正常应用、植入安全样例及其修复版本，没有添加 nosec 或跳过检测规则来消除告警。'),
 code('python -m bandit -r analyze/baseline/market `\n  -c analyze/Bandit/bandit.yaml -f json `\n  -o analyze/Bandit/baseline_raw.json\npython -m bandit -r project/lab_mutants/security.py -f json\npython -m bandit -r project/market -f json'),
 p('基线应用产生 15 条告警，植入样例产生 4 条。依照手册每个工具至多核验五项的要求，选择三条植入告警和两条基线告警。其余 14 条保留原始结果，未自动归类。'),
 table(['报告','规则与位置','核验结果'],[[v['id'],f"{v['rule']}，security.py:{v['Line']}",v['reason']] for v in bt.values()]+[[v['id'],f"B608，{Path(v['File']).name}:{v['Line']}",v['reason']] for v in bf.values()],[45,125,325]),
 h('误报分析与重新扫描'),
 p('两项 B608 告警主要依据字符串构造 SQL 的语法模式，未完整追踪标识符来源。insert 的表名和字段来自内部调用；search 的列名、条件结构来自固定模板，外部值通过占位符绑定。结合调用路径与检索测试，这两项在当前项目中判定为误报。'),
 p('修复样例改用 PBKDF2、secrets 和内部字符串处理，重新扫描 repaired_mutants_raw.json 为零告警。正常应用修复后仍有 15 条原始告警；本实验没有把尚未核验的告警一概判为误报，也没有宣称整个应用已没有安全问题。'))

llm=read('analyze/ChatGPT/true_positive.json')
section('三 大语言模型分析',
 p('使用 Codex 当前会话分析关键源码，包括 account、http、common、database、search、audit、catalog、credit、states，以及 trade 的期限守卫，同时检查两项植入逻辑。prompt_and_review.md 整理本轮任务说明与结论，不冒充完整聊天导出，也不填写不可核实的外部模型版本。'),
 h('提示设计'),
 p('请以实验三为基线，检查账号注册与会话验证、HTTP JSON 边界、SQL 整数范围、商品角色和所有者守卫。每个候选缺陷应给出源码位置、触发输入、错误行为、影响及修复办法；区分原有缺陷与植入缺陷，不因内部 SQL 拼接就直接认定注入；通过真实请求、回归测试或形式化反例核验结论，不把局部验证扩大为整体正确性证明。'),
 table(['编号','源码位置','经运行核验的结果'],[[v['id'],f"{Path(v['File']).name}:{v['Line']}",v['reason']] for v in llm.values()],[45,115,335]),
 h('结果检查'),
 p('本次选择的五项报告均通过实际输入或反例确认，记录在 true_positive.json；false_positive.json 保留空对象。零误报仅描述这五项选择报告，不能据此推出模型整体误报率、漏报率或可靠性。'),
 p('D1-D3 通过基线与修复版的相同 HTTP 请求比较，M4-M5 通过直接单元反例和 CrossHair 交叉核验。模型对其余植入安全样例的检测能力未计入本次五项统计。'))

section('四 形式化工具 CrossHair',
 p('数据库事务、HTTP 与线程不适合直接作为本项目的符号执行入口，因此选择支持 Python 的 CrossHair，用 PEP 316 契约约束无副作用的关键规则，底层使用 Z3 寻找反例。验证范围包括从查询代码逐字提取的 OFFSET 算术表达式、两项植入守卫及修复实现。'),
 code('def baseline_offset(page: int, size: int) -> int:\n    """\n    pre: 1 <= page <= 2**63 - 1\n    pre: 1 <= size <= 100\n    post: 0 <= __return__ <= 2**63 - 1\n    """\n    return (page - 1) * size'),
 code('python -m crosshair check analyze/CrossHair/baseline_contracts.py `\n  --analysis_kind=PEP316 --report_all --per_condition_timeout=10\npython -m crosshair check analyze/CrossHair/fixed_contracts.py `\n  project/lab_mutants/fixed.py --analysis_kind=PEP316 `\n  --report_all --per_condition_timeout=15'),
 table(['对象','实际反例'],[['D2 偏移范围','page=4611686018427387906，size=2，结果为 9223372036854775810，超过 signed BIGINT。'],['M4 截止条件','deadline_open(0, 0) 错误返回 True。'],['M5 权限条件','owner == actor 且 role 不是 SELLER 时仍返回 True。']],[100,395]),
 p('修复偏移契约直接调用生产 page_offset：正常返回应精确等于 (page-1)*size；溢出应触发 BusinessError，适配器用 -1 表示正常拒绝。另验证实际 OwnerGuard 和两项植入逻辑的修复版本。四项契约均输出 Confirmed over all paths。'),
 p('该确认仅适用于列出的契约、前置条件和符号执行模型，没有验证数据库、网络、线程或整个交易系统，不能描述为系统整体形式化证明。'))

section('五 植入缺陷与工具比较',
 p('手册中的内存泄漏、重复释放等是缺陷示例。Python 项目不手工管理堆内存，本实验选择适合项目语言的安全及业务逻辑缺陷。植入样例位于 project/lab_mutants，正常应用不导入；危险 shell 函数只扫描、未执行。'),
 table(['编号','主动植入的缺陷','本次确认检出的工具'],[['M1','密码摘要改为 MD5，CWE-327。','Bandit B324'],['M2','安全令牌使用 random.randint，CWE-330。','Bandit B311'],['M3','用户输入拼接 shell=True，CWE-78。','Bandit B602'],['M4','截止条件由 < 改为 <=，CWE-193。','Codex，CrossHair'],['M5','角色与所有者条件由 and 改为 or，CWE-863。','Codex，CrossHair']],[40,280,175]),
 table(['工具','选择报告','TP','FP','选择告警误报比例'],[[k,str(v['selected_reports']),str(v['true_positive']),str(v['false_positive']),f"{v['selected_report_false_alarm_fraction']:.0%}"] for k,v in comparison.items()],[100,85,55,55,200]),
 p('比例使用 FP/(TP+FP)，只反映选择告警的核验情况。未统计全部真实阴性，不能计算分类意义的 FP/(FP+TN)，也不能据选择样本计算总体召回率。未核验的工具与缺陷组合应记为未评估，而不是未检出。'),
 p('Bandit 适合快速扫描危险 API，但动态 SQL 容易缺少上下文；模型能连接 HTTP、业务和数据库边界，但需要运行证据约束判断；CrossHair 能给出精确局部反例，但需要契约并限制副作用。类似 Python Web 项目适合将三者与可复现测试组合使用。'))

section('六 单元测试与覆盖率',
 p('选择 JSON 对象输入解析作为重点子功能，以等价类和边界值方法测试正常对象、错误语法、非对象根节点、编码、引号转义及嵌套深度。test/unit/test_json_input.py 有 23 条参数化用例，超过手册要求的十条。'),
 table(['测试组','用例数','预期输出与实际结果'],[['合法对象、嵌套、Unicode 与转义',8,'返回原对象，全部符合预期。'],['错误语法、非对象、非法编码',11,'BusinessError 400，全部符合预期。'],['深度 1、64、65、1100',4,'1/64 接受，65/1100 拒绝，全部符合预期。'],['有效及无效金额',12,'正确转为分或拒绝，全部通过。'],['OFFSET 正常边界与乘积溢出',5,'正常精确计算，超界 400，全部通过。'],['ID 上界与植入缺陷修复',3,'BIGINT 边界、守卫及安全修复样例通过。']],[245,50,200]),
 p('新增确定性单元测试共 43 条；结合继承的 33 项回归测试、新增 6 项 HTTP 集成测试、3 项性质测试，pytest 共收集并通过 85 项测试，另有 11 个 unittest 子测试通过。JUnit 汇总数包含子测试为 96，XML 中独立 testcase 元素有 85 个；逐用例 CSV 按这 85 项列出。'),
 code('python -m pytest project/tests test/unit test/integration test/fuzz `\n  -c test/pytest.ini -v --hypothesis-show-statistics `\n  --cov=market.request_validation --cov-branch --cov-fail-under=80'),
 table(['指标','实际结果'],[['语句覆盖','29/29，100%'],['分支覆盖','16/16，100%'],['缺失语句与分支','均为 0'],['pytest 最终结果','85 passed，11 subtests passed，47.44 s']],[240,255]),
 p('覆盖率限定于 market.request_validation，不代表整个项目达到 100%。HTML、JSON、JUnit、原始日志和逐用例 CSV 均保存在 test。'),
 pic('test/records/screenshots/coverage.png','图 1　实际覆盖率 HTML 页面的浏览器截图。'))

before=read('test/records/http_baseline.json')['cases'];after=read('test/records/http_fixed.json')['cases']
section('七 集成测试与真实 HTTP 对比',
 p('采用自底向上的集成方法，组合数据库、业务服务、审计、通知和真实 HTTP 服务器。服务器绑定本机随机空闲端口，通过 HTTPConnection 发请求，不绕过路由或会话。继承的 HTTP 测试覆盖登录与 CSRF、越权拒绝、预约至交付完成、超时扫描等，本次新增六项边界集成测试。'),
 p('按助教新增规定复核，同一条完整交易流程测试实际调用 account、catalog、trade、credit、notify、audit 六个业务模块，另涉及 HTTP、状态机和数据库。模块之间通过真实调用协作，满足一组至少五个模块；运行时追踪记录保存在 test/records/integration_modules.json。'),
 table(['新增测试','预期与实际'],[['非 ASCII 邀请码','无效值返回 403，通过。'],['非 ASCII CSRF','无效值返回 403，通过。'],['产品、订单、通知、预约超界 ID','均返回 400，通过。'],['商品及日志的组合分页溢出','均返回 400，通过。'],['中文配置邀请码与输入匹配','管理员注册 201，通过。'],['5000 层 JSON 后健康检查','请求 400，健康检查仍为 200，通过。']],[260,235]),
 h('相同畸形请求的前后结果'),
 table(['请求','基线实际','修复预期 / 实际'],[[a['id'],str(a['actual']),f"{b['expected']} / {b['actual']}"] for a,b in zip(before,after)],[270,90,135]),
 p('六组请求在基线均进入 500 分支，修复后返回预期 400/403。test/reproduce_http.py 在两个源码目录分别运行，响应 JSON 与完整异常堆栈均已保存。两版 HTTP 主进程均未退出，健康接口仍可访问。'),
 p('本地应用界面的真实截图见本报告附录，原图保存在 test/records/screenshots/application.png。'))

section('八 模糊测试与异常复现',
 p('使用 Hypothesis 生成式模糊测试，直接调用 Python 项目的业务与 JSON 解析边界。本实验没有使用或宣称使用 AFL++ 覆盖率引导插桩。失败判据为非预期 Python 异常；BusinessError 400/403 是正常拒绝。'),
 p('分别生成 Unicode 邀请码、BIGINT 范围内的页码与页大小组合、1-10000 层 JSON。find 使用 derandomize=True、database=None、max_examples=2000，寻找并缩减失败输入。以下为本次保存结果，不宣称其是数学意义的全局最小反例。'),
 table(['目标','保存输入','异常','尝试数'],[[x['id'],repr(x['value']),x['baseline']['type'],str(x['attempts_including_shrinking'])] for x in fuzz],[130,195,110,60]),
 p('尝试数含搜索和缩减调用，不等于互不重复的样例数。JSON 触发深度依赖 Python 实现和调用栈；真实 HTTP 对比另采用 5000 层输入，未将初次猜测深度当作实验结论。'),
 table(['独立测试进程重放','基线退出码','修复退出码'],[['D1 TypeError','1','0'],['D2 OverflowError','1','0'],['D3 RecursionError','1','0']],[275,110,110]),
 p('三个基线测试驱动均因未捕获异常终止，保留了 traceback；修复版正常拒绝输入并以 0 退出。这是独立测试驱动的异常终止，HTTP 服务主进程没有退出，也没有原生段错误。'),
 code('python test/fuzz/discover.py --source baseline\npython test/fuzz/discover.py --source fixed\npython test/fuzz/reproduce_crashes.py'),
 p('修复后对 JSON 往返、金额无非预期异常、偏移精确且有界三项性质各执行 300 个有效通过样例，共 900 个。JSON 生成时 23 个无效候选被工具丢弃，不是产品失败。corpus 保存缩减输入和请求体，records 保存异常堆栈、响应及重放退出码。'))

section('九 缺陷定位与修复',
 p('本实验修复三类原有缺陷 D1-D3，不将主动植入样例当作原本存在的业务错误。修复前源码保存在 analyze/baseline，其 SHA256 清单可用于检查未被改写；修复后的应用在 project。'),
 table(['缺陷','定位与原因','修复及验证'],[['D1 验证字符串','account.register / authenticate 直接 compare_digest 非 ASCII str，触发 TypeError。','邀请码按 UTF-8 字节比较；CSRF 先验证 ASCII。错误值 403，正确中文邀请码可注册。'],['D2 SQL 整数边界','http 路径 ID 直接 int；search/audit 未限制 OFFSET 乘积。','ID 统一 integer；新增 page_offset 校验最终偏移。HTTP、性质测试与符号契约通过。'],['D3 JSON 嵌套','http._body 直接递归解码，未处理 RecursionError。','新增 json_object，扫描引号、转义与容器深度，限制 64 层并处理残余递归异常。23 个边界用例与 300 个对象性质样例通过。']],[75,195,225]),
 h('实现要点'),
 code('hmac.compare_digest(invitation.encode("utf-8"),\n                    self.admin_invite.encode("utf-8"))\n\nitem_id = integer(match[1], "资源 ID")\n\ndef page_offset(page: int, size: int) -> int:\n    offset = (page - 1) * size\n    require(0 <= offset <= 2**63 - 1, "分页位置超出有效范围", 400)\n    return offset'),
 p('五项植入样例分别给出修复版本：PBKDF2 替代 MD5，secrets 替代普通随机数，内部处理替代 shell 拼接，期限改为严格小于，角色及所有者条件改为 and。正常 market 包不引用这些样例；构建脚本只打包 market，pyz 不包含 lab_mutants。'),
 p('修复后 Python 编译、Ruff、JavaScript 语法检查与 pyz 构建通过。原有 33 项测试通过，继续验证交易状态、并发预约、事务回滚、审计不可修改和权限隔离等原功能。'))

section('十 持续集成配置 上',
 p('工作流名为 Lab4 analysis and tests。实际生效文件位于现有 SE-project 大仓库根目录 .github/workflows/ci.yml，project/.github/workflows/ci.yml 保存完全一致的材料副本，无需创建新远程仓库。'),
 p('工作流在 main 的 push、面向 main 的 pull_request 和手动触发时运行。使用 Ubuntu、Python 3.12 和固定依赖，工作目录指向第四次实验提交根目录。下面两页合起来为完整工作流，保留关键配置注释。'),
 code('\n'.join(ci[:33])),
 p('requirements-lock.txt 固定本次实际安装的依赖版本，PYTHONPATH 指向 project，使继承测试和实验四测试使用同一修复版代码。'))
section('十一 持续集成配置 下',code('\n'.join(ci[33:])),
 p('测试步骤覆盖全部继承与新增用例，并对目标子功能设置 80% 的覆盖门槛；随后运行四项修复契约。最后上传 JUnit 与覆盖率 XML，失败时也保留诊断材料。'),
 h('云端运行与截图状态'),
 p('已推送到现有仓库 qiaoyi1234/SE-project，主分支为 main。本报告采用提交 '+ci_status['head_sha']+' 的真实云端运行作为证据，事件为 '+ci_status['event']+'，工作流为 '+ci_status['workflow']+'，结果为 Success。'),
 p('运行编号 #'+str(ci_status['run_number'])+'；运行链接：'+ci_status['run_url']+'。全部 12 个执行及收尾步骤成功，包括完整测试、六业务模块集成流程和四项形式化契约，API 返回零告警。真实触发页、整页步骤图和便于阅读的步骤区域截图均保留于 test/records/screenshots，并在附录中展示。'),
 p('推送前复核修正了依赖锁文件中的本机 wheel 路径，改为可从包索引安装的固定版本；首次云端成功后，按官方已发布版本更新 Actions，消除了旧 Node20 兼容提示，并再次通过云端验证。基线清单路径改用跨平台分隔符，原始文件哈希保持不变。'))

section('十二 大模型辅助与复现说明',
 *[p(value) for value in (ROOT/'report/大模型辅助过程与心得_用户定稿.txt').read_text(encoding='utf-8-sig').strip().split('\n\n')],
)
section('十三 复现与提交说明',
 h('本地运行与复现'),code('cd project\npython -m market --port 8084 --seed-demo\n# From the submission root, using the lab virtual environment:\npython test/run_lab.py --stage all'),
 p('Windows 可双击 project/run.cmd，在浏览器打开 http://127.0.0.1:8084。演示账号 admin、seller、buyer，密码均为 Demo12345。根目录一键验证.cmd 可重新执行分析和测试；report 中保存可编辑 HTML 与生成脚本。'),
 h('参考资料与证据'),
 p('实验手册：上级目录《实验四：软件分析、测试与修复》PDF，第 1-5 页。证据：analyze 中各工具 raw 输出和 TP/FP JSON；test/records 中 all_tests.txt、junit.xml、coverage.json、HTTP、模糊与进程重放记录；test/test_case_results.csv 按 85 项顶层用例列出结果。'),
 p('官方文档（访问日期 2026-12-03）：Bandit Configuration，https://bandit.readthedocs.io/en/latest/config.html；CrossHair Contracts，https://crosshair.readthedocs.io/en/stable/contracts.html；Hypothesis API，https://hypothesis.readthedocs.io/en/latest/reference/api.html；pytest-cov Reporting，https://pytest-cov.readthedocs.io/en/latest/reporting.html；GitHub Building and testing Python，https://docs.github.com/en/actions/tutorials/build-and-test-code/python。'),
 p('提交包为实验4_241220173_乔轶.zip，压缩根目录包含实验报告.pdf、project、analyze 和 test。手册截止时间为 2026 年 12 月 19 日 00:10。'))

section('附录一 本地运行界面', p('修复版使用独立临时演示数据运行，通过买家账号实际登录，商品列表正常显示。下图为浏览器原始截图，未重绘或替换数据。'), pic('test/records/screenshots/application.png','图 2　实验四应用的真实本地浏览器界面。'))

section('附录二 GitHub Actions 触发与结果',
 p('以下截图来自真实 GitHub Actions 页面，与下一页步骤截图属于同一运行，未改写网页或绘制结果。'),
 table(['字段','真实值'],[['工作流',ci_status['workflow']],['事件 / 分支','push / main'],['运行与任务编号',str(ci_status['run_id'])+' / '+str(ci_status['job_id'])],['测试提交',ci_status['head_sha']],['运行结果','Success；所有步骤成功；零告警'],['运行链接',ci_status['run_url']]],[110,385]),
 pic('test/records/screenshots/ci-summary.png','图 3　实际 GitHub 触发事件及 Success 摘要。'))
section('附录三 GitHub Actions 全部步骤',
 p('同一运行的任务页显示全部步骤成功。GitHub 当前界面用步骤勾选与绿色任务状态表示成功；原始整页截图 ci-steps.png 和区域截图 ci-steps-detail.png 均保留，逐步骤原始数据见 test/records/ci/jobs.json。'),
 pic('test/records/screenshots/ci-steps-detail.png','图 4　实际任务的全部执行及收尾步骤，均成功。'),
 p('任务链接：'+ci_status['job_url']+'。截图与官方 API 交叉核验，未将本地测试结果当作云端成功证据。'))

pdfmetrics.registerFont(TTFont('CN',r'C:\Windows\Fonts\simsun.ttc',subfontIndex=0))
pdfmetrics.registerFont(TTFont('BoldCN',r'C:\Windows\Fonts\msyh.ttc',subfontIndex=0))
styles={
 'p':ParagraphStyle('body',fontName='CN',fontSize=10.5,leading=17,spaceAfter=9,wordWrap='CJK'),
 'h':ParagraphStyle('heading',fontName='BoldCN',fontSize=12,leading=19,spaceBefore=7,spaceAfter=7,keepWithNext=True),
 'title':ParagraphStyle('title',fontName='BoldCN',fontSize=18,leading=27,spaceAfter=14),
 'cell':ParagraphStyle('cell',fontName='CN',fontSize=9,leading=14,wordWrap='CJK'),
 'head':ParagraphStyle('head',fontName='BoldCN',fontSize=9,leading=14,wordWrap='CJK'),
 'caption':ParagraphStyle('caption',fontName='CN',fontSize=9,leading=13,alignment=1,spaceAfter=8),
 'code':ParagraphStyle('code',fontName='CN',fontSize=8.2,leading=11,backColor=colors.HexColor('#f4f6f8'),borderPadding=6,spaceAfter=10),
}
def para(value,style='p'):return Paragraph(html.escape(str(value)).replace('\n','<br/>'),styles[style])
story=[];web=[]
for index,(title,blocks) in enumerate(sections):
 if index:story.append(PageBreak())
 story.append(para(title,'title'));parts=['<section><h1>'+html.escape(title)+'</h1>']
 for block in blocks:
  kind=block[0]
  if kind in ['p','h']:
   story.append(para(block[1],kind));tag='h2' if kind=='h' else 'p';parts.append(f'<{tag}>'+html.escape(block[1])+f'</{tag}>')
  elif kind=='code':
   story.append(Preformatted(block[1],styles['code']));parts.append('<pre>'+html.escape(block[1])+'</pre>')
  elif kind=='table':
   _,heads,rows,widths=block
   t=Table([[para(x,'head') for x in heads]]+[[para(x,'cell') for x in row] for row in rows],colWidths=widths,repeatRows=1,hAlign='LEFT')
   t.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('BACKGROUND',(0,0),(-1,0),colors.HexColor('#e9eef4')),('GRID',(0,0),(-1,-1),.4,colors.HexColor('#ccd3dc')),('LEFTPADDING',(0,0),(-1,-1),7),('RIGHTPADDING',(0,0),(-1,-1),7),('TOPPADDING',(0,0),(-1,-1),6),('BOTTOMPADDING',(0,0),(-1,-1),6)]))
   story.extend([t,Spacer(1,9)])
   parts.append('<table><thead><tr>'+''.join('<th>'+html.escape(str(x))+'</th>' for x in heads)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+html.escape(str(x))+'</td>' for x in row)+'</tr>' for row in rows)+'</tbody></table>')
  elif kind=='image' and (ROOT/block[1]).exists():
   image=Image(str(ROOT/block[1]));ratio=min(495/image.imageWidth,(570 if block[1].endswith("application.png") else (570 if "ci-" in block[1] else 155))/image.imageHeight);image.drawWidth=image.imageWidth*ratio;image.drawHeight=image.imageHeight*ratio
   story.extend([image,para(block[2],'caption')]);parts.append('<figure><img src="../'+html.escape(block[1])+'"><figcaption>'+html.escape(block[2])+'</figcaption></figure>')
 parts.append('</section>');web.append(''.join(parts))
def footer(canvas,doc):
 canvas.saveState();canvas.setFont('CN',8);canvas.setFillColor(colors.HexColor('#555555'));canvas.drawString(50,25,'实验四 软件分析、测试与修复　241220173 乔轶　2026-12-03 至 12-05');canvas.drawRightString(A4[0]-50,25,str(doc.page));canvas.restoreState()
SimpleDocTemplate(str(ROOT/'实验报告.pdf'),pagesize=A4,leftMargin=50,rightMargin=50,topMargin=43,bottomMargin=44,title='实验四 软件分析、测试与修复',author='乔轶 241220173').build(story,onFirstPage=footer,onLaterPages=footer)
css='body{font-family:"Microsoft YaHei",SimSun,serif;color:#17202b;background:#eef1f5;margin:0}section{background:white;max-width:820px;margin:24px auto;padding:38px 48px}h1{font-size:23px}h2{font-size:17px}p{font-size:15px;line-height:1.85}table{border-collapse:collapse;width:100%;font-size:13px;line-height:1.65;margin:16px 0}th,td{border:1px solid #ccd3dc;padding:9px;text-align:left;vertical-align:top}th{background:#e9eef4}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f4f6f8;padding:16px;font:12px/1.6 Consolas,SimSun,monospace}img{max-width:100%}figcaption{text-align:center;font-size:13px}@media print{body{background:white}section{page-break-before:always;margin:0;padding:0}section:first-child{page-break-before:auto}@page{size:A4;margin:20mm}}'
(ROOT/'report/实验报告_可编辑.html').write_text('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>实验四 软件分析、测试与修复</title><style>'+css+'</style><body>'+''.join(web)+'</body></html>',encoding='utf-8')
(ROOT/'report/report_content.json').write_text(json.dumps(sections,ensure_ascii=False,indent=2),encoding='utf-8')
print('Generated PDF and editable HTML; sections:',len(sections))
