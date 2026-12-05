"""Build selected TP/FP records from actual analyzer output and verified cases."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def read(name):
    return json.loads((ROOT/name).read_text(encoding="utf-8-sig"))

def write(name,value):
    (ROOT/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")


def location(file,needle):
    path=ROOT/file
    for index,line in enumerate(path.read_text(encoding="utf-8").splitlines(),1):
        if needle in line:return index,line.strip()
    raise ValueError((file,needle))

raw=read("analyze/Bandit/mutants_raw.json")["results"]
true={}
for index,(rule,identifier,reason,repair) in enumerate([
    ("B324","M1","将 MD5 用于密码摘要，不适合密码保护。","fixed.password_digest 使用带 salt 的 PBKDF2-HMAC-SHA256。"),
    ("B311","M2","使用 random.randint 生成安全令牌，随机源不具备密码学强度且空间很小。","fixed.reservation_token 使用 secrets.token_urlsafe。"),
    ("B602","M3","将外部 keyword 拼接到 shell 命令，存在命令注入风险。只做静态扫描，未执行该危险函数。","fixed.literal_search 使用 Python 字符串处理，不启动 shell。"),
],1):
    finding=next(a for a in raw if a["test_id"]==rule)
    true[str(index)]={"id":identifier,"CWE":"CWE-"+str(finding["issue_cwe"]["id"]),"name":finding["test_name"],"File":finding["filename"].replace('\\','/'),"Line":finding["line_number"],"At":finding["code"],"origin":"injected","rule":rule,"verdict":"TP","reason":reason,"repair":repair,"evidence":["analyze/Bandit/mutants_raw.json","analyze/Bandit/repaired_mutants_raw.json"]}
false={}
raw=read("analyze/Bandit/baseline_raw.json")["results"]
for index,(filename,reason) in enumerate([
    ("database.py","insert 的 table 和 values 键来自内部服务调用的常量，外部值以 placeholders 和绑定参数传入；未发现请求输入控制 SQL 标识符的调用路径。"),
    ("search.py","WHERE 结构来自固定筛选模板，column 来自代码内 title/category_tag 白名单，keyword 等外部值加入 params 绑定；动态拼接本身不构成这里所报告的 SQL 注入。"),
],1):
    finding=next(a for a in raw if Path(a["filename"]).name==filename and a["test_id"]=="B608")
    false[str(index)]={"id":"FP-B"+str(index),"CWE":"CWE-89","name":finding["test_name"],"File":finding["filename"].replace('\\','/'),"Line":finding["line_number"],"At":finding["code"],"origin":"baseline","rule":"B608","verdict":"FP","reason":reason,"evidence":["analyze/Bandit/baseline_raw.json","project/tests/test_business.py::CatalogTests::test_search_combination_paging_ranges_and_wildcard_literals"]}
write("analyze/Bandit/true_positive.json",true);write("analyze/Bandit/false_positive.json",false)
llm={}
for index,(identifier,file,needle,cwe,name,reason,evidence) in enumerate([
    ("D1","analyze/baseline/market/account.py","hmac.compare_digest(invitation", "CWE-20","NonAsciiSecretComparison","非 ASCII str 触发 TypeError，真实 HTTP 基线两种请求均 500，修复后 403。","test/records/http_fixed.json"),
    ("D2","analyze/baseline/market/search.py","(page - 1) * size", "CWE-20","UnboundedSqlInteger","路由 ID 与乘积 OFFSET 未覆盖数据库 BIGINT 边界，真实 HTTP 三种请求 500，修复后 400。","test/records/http_fixed.json"),
    ("D3","analyze/baseline/market/http.py","result = json.loads(data)", "CWE-674","UnboundedJsonNesting","过深 JSON 抛 RecursionError，基线真实 HTTP 500，修复后 400。","test/records/fuzz_baseline.json"),
    ("M4","project/lab_mutants/rules.py","return now <= deadline", "CWE-193","DeadlineOffByOne","截止时刻 now == deadline 时错误放行，单元反例与 CrossHair 一致。","analyze/CrossHair/crosshair_mutants.txt"),
    ("M5","project/lab_mutants/rules.py",'return role == "SELLER" or', "CWE-863","OwnerAuthorizationOr","角色与所有者条件被 or 连接，非卖家也可能放行。","test/unit/test_validation.py"),
],1):
    line,at=location(file,needle)
    llm[str(index)]={"id":identifier,"CWE":cwe,"name":name,"File":file,"Line":line,"At":at,"origin":"injected" if identifier.startswith('M') else "baseline","verdict":"TP","reason":reason,"evidence":[evidence],"provenance":"Current Codex session; prompt_and_review.md is a task summary, not a complete conversation export."}
write("analyze/ChatGPT/true_positive.json",llm);write("analyze/ChatGPT/false_positive.json",{})
formal={}
for index,(identifier,file,needle,cwe,name,reason,log) in enumerate([
    ("D2","analyze/CrossHair/baseline_contracts.py","post:","CWE-20","SqlOffsetBound","反例 baseline_offset(4611686018427387906, 2) 返回 9223372036854775810，超过 2**63-1。","crosshair_baseline.txt"),
    ("M4","project/lab_mutants/rules.py","post:","CWE-193","DeadlineBoundary","反例 deadline_open(0,0) 错误返回 True。","crosshair_mutants.txt"),
    ("M5","project/lab_mutants/rules.py",'post: __return__ == (role',"CWE-863","OwnerGuardMutation","非 SELLER 且 owner==actor 的符号反例错误返回 True。","crosshair_mutants.txt"),
],1):
    line,at=location(file,needle)
    formal[str(index)]={"id":identifier,"CWE":cwe,"name":name,"File":file,"Line":line,"At":at,"origin":"baseline_extraction" if identifier=="D2" else "injected","verdict":"TP","reason":reason,"evidence":["analyze/CrossHair/"+log,"analyze/CrossHair/crosshair_fixed.txt"],"scope":"Local pure-function contracts; no database/network/whole-program proof claimed."}
write("analyze/CrossHair/true_positive.json",formal);write("analyze/CrossHair/false_positive.json",{})
stats={}
for name in ["Bandit","ChatGPT","CrossHair"]:
    tp=len(read(f"analyze/{name}/true_positive.json"));fp=len(read(f"analyze/{name}/false_positive.json"))
    assert tp+fp<=5
    stats[name]={"selected_reports":tp+fp,"true_positive":tp,"false_positive":fp,"selected_report_false_alarm_fraction":fp/(tp+fp)}
write("analyze/tool_comparison.json",{"denominator":"FP/(TP+FP) among selected reports, not FPR=FP/(FP+TN); TN and complete recall are unknown.","baseline_bandit_raw_reports":15,"mutant_bandit_raw_reports":4,"bandit_unreviewed_reports":14,"tools":stats})
print(json.dumps(stats,ensure_ascii=False,indent=2))
