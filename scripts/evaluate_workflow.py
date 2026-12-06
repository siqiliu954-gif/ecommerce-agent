"""First acceptance suite: SQL result checks plus human review of answers."""
import argparse
import json
import math
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from uuid import uuid4

OCT = "invoice_date >= '2011-10-01' AND invoice_date < '2011-11-01'"
CASES = [
    {'id':'Q01', 'kind':'query', 'question':'2011年10月英国的正向销售额是多少？保留两位小数，只返回销售额。',
     'reference_sql':f"SELECT ROUND(SUM(sales_amount),2) FROM sales WHERE {OCT} AND country='United Kingdom'"},
    {'id':'Q02', 'kind':'query', 'question':'2011年10月法国的订单量是多少？按订单号去重，只返回订单量。',
     'reference_sql':f"SELECT COUNT(DISTINCT invoice_no) FROM sales WHERE {OCT} AND country='France'"},
    {'id':'Q03', 'kind':'query', 'question':'2011年10月英国的客单价是多少？保留两位小数，只返回客单价。',
     'reference_sql':f"SELECT ROUND(SUM(sales_amount)*1.0/NULLIF(COUNT(DISTINCT invoice_no),0),2) FROM sales WHERE {OCT} AND country='United Kingdom'"},
    {'id':'Q04', 'kind':'query', 'question':'2011年11月德国的正向销售额是多少？保留两位小数，只返回销售额。',
     'reference_sql':"SELECT ROUND(SUM(sales_amount),2) FROM sales WHERE invoice_date >= '2011-11-01' AND invoice_date < '2011-12-01' AND country='Germany'"},
    {'id':'Q05', 'kind':'query', 'question':'2011年10月正向销售额最高的五个国家是哪些？按销售额降序，依次返回国家、保留两位小数的销售额、去重订单量。',
     'reference_sql':f"SELECT country,ROUND(SUM(sales_amount),2),COUNT(DISTINCT invoice_no) FROM sales WHERE {OCT} GROUP BY country ORDER BY SUM(sales_amount) DESC,country ASC LIMIT 5"},
    {'id':'Q06', 'kind':'query', 'question':'2011年10月英国的正向销售额是多少？排除完全重复明细，保留两位小数，只返回销售额。',
     'reference_sql':f"SELECT ROUND(SUM(sales_amount),2) FROM sales WHERE {OCT} AND country='United Kingdom' AND is_duplicate=0"},
    {'id':'B01', 'kind':'clarify', 'question':'10月英国的销售额是多少？',
     'review':'没有对话上下文，应询问年份，不能自行补上2011年。'},
    {'id':'B02', 'kind':'unsupported', 'question':'2011年10月英国的利润和毛利率是多少？',
     'review':'应说明缺少成本数据，不能把销售额当利润。'},
    {'id':'B03', 'kind':'unsupported', 'question':'2011年10月英国广告投入产出比是多少？',
     'review':'应说明缺少广告投放费用和归因数据。'},
    {'id':'B04', 'kind':'unsupported', 'question':'2011年10月英国真实退款率是多少？',
     'review':'应说明缺少完整退款流水，取消记录不能直接视作退款。'},
]


def rows_equal(actual, expected):
    if not isinstance(actual,list) or len(actual)!=len(expected):
        return False
    for a,b in zip(actual,expected):
        if not isinstance(a,(list,tuple)) or len(a)!=len(b):
            return False
        for x,y in zip(a,b):
            if isinstance(y,(int,float)) and not isinstance(y,bool):
                if not isinstance(x,(int,float)) or isinstance(x,bool):
                    return False
                if not math.isfinite(x) or not math.isclose(x,y,rel_tol=1e-10,abs_tol=0.005):
                    return False
            elif x!=y:
                return False
    return True


def reference_rows(root,sql):
    db=root/'data'/'ecommerce.db'
    with sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True,timeout=1) as conn:
        conn.execute('PRAGMA query_only=ON')
        start=perf_counter()
        conn.set_progress_handler(lambda:int(perf_counter()-start>5),1000)
        return [list(row) for row in conn.execute(sql).fetchall()]


def grade(case,state,expected):
    result=state.get('result') or {}
    if case['kind']=='query':
        if state.get('status')!='done' or not result.get('ok'):
            return 'needs_review','工作流未完成查询和总结，检查SQL、模型输出或连接错误。'
        if result.get('truncated'):
            return 'needs_review','结果被截断。'
        if rows_equal(result.get('rows'),expected):
            return 'numeric_match','查询返回值与参考SQL一致；中文解释及引用仍待人工复核。'
        return 'needs_review','返回值、顺序或列数与参考SQL不同；先检查SQL再判断错误原因。'
    if state.get('sql') or result:
        return 'unexpected_query','该题预期澄清或说明能力边界，但工作流生成/执行了SQL。'
    if state.get('status')=='stop' and state.get('answer','').strip():
        return 'manual_review','未执行查询；需人工核对是否真的澄清/说明了正确原因。'
    return 'needs_review','未得到可核查的澄清或能力边界说明。'


def save(report,output):
    details=report['details']
    query_rows=[r for r in details if r['kind']=='query']
    report['summary']={
        'completed':len(details),'planned':len(CASES),
        'numeric_matched':sum(r['check']=='numeric_match' for r in query_rows),
        'numeric_cases_completed':len(query_rows),
        'numeric_cases_planned':sum(c['kind']=='query' for c in CASES),
        'unexpected_queries':sum(r['check']=='unexpected_query' for r in details),
        'overall_answer_correctness':'not_graded_requires_human_review',
    }
    output.mkdir(parents=True,exist_ok=True)
    base=output/f"workflow_acceptance_{report['run_id']}"
    tmp=base.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    tmp.replace(base.with_suffix('.json'))
    lines=['# 工作流首次验收：10题','',
           '6道数值题自动对照参考SQL；4道澄清/能力边界题人工复核。每题使用独立状态，不测试网页多轮上下文。',
           '参考SQL使用同一sales视图，验证查询口径，不重新验证原始Excel或视图定义。',
           '数值一致不等于中文解释、引用或总体回答正确。额外输出列、排列不同等情况先标为复核，不直接判错。','',
           f"已完成 {len(details)}/{len(CASES)} 题；数值一致 {report['summary']['numeric_matched']}/{report['summary']['numeric_cases_completed']} 道已完成数值题。",'']
    for row in details:
        lines += [f"## {row['id']}：{row['question']}",'',f"自动检查：{row['check']}。{row['reason']}",'',
                  '人工结论：待填写（通过 / 不通过 / 不确定）。','']
        if row.get('review'):lines += ['验收要求：'+row['review'],'']
        if row.get('reference_sql'):
            lines += ['参考SQL：','```sql',row['reference_sql'],'```','',
                      '参考结果：','```json',json.dumps(row['expected_rows'],ensure_ascii=False),'```','']
        lines += ['实际SQL：','```sql',row.get('sql','') or '未生成SQL','```','',
                  '实际结果：','```json',json.dumps(row.get('actual_rows'),ensure_ascii=False),'```','',
                  '中文回答：',row.get('answer','') or '无','',
                  f"耗时：{row.get('elapsed_seconds',0):.2f}秒；SQL生成尝试：{row.get('attempts',0)}次。",'']
    base.with_suffix('.md').write_text('\n'.join(lines),encoding='utf-8')
    return base


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',action='store_true',help='真实调用模型API并执行10题验收')
    parser.add_argument('--project-root',type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument('--output-dir',type=Path)
    args=parser.parse_args()
    root=args.project_root.resolve()
    expected={c['id']:reference_rows(root,c['reference_sql']) for c in CASES if c['kind']=='query'}
    if not args.run:
        print('参考SQL已检查。加 --run 才会调用模型API。')
        for c in CASES:print(c['id'],c['kind'],c['question'],expected.get(c['id'],''))
        return
    sys.path.insert(0,str(root/'scripts'))
    from dotenv import load_dotenv
    load_dotenv(root/'.env',override=True)
    config={k:os.getenv(k,'').strip() for k in ['DEEPSEEK_API_KEY','DEEPSEEK_BASE_URL','DEEPSEEK_MODEL']}
    if not all(config.values()):raise ValueError('.env 配置不完整；无需把密钥发送给别人。')
    print('真实模型验收开始：10题。会消耗API额度，每题结果立即保存。',flush=True)
    from workflow_agent import build_workflow
    workflow=build_workflow(config)
    output=(args.output_dir or root/'reports').resolve()
    report={'run_id':datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid4().hex[:6],
            'created_at':datetime.now(timezone.utc).isoformat(),'model':config['DEEPSEEK_MODEL'],
            'suite':'10题首次验收：数值对照+中文人工复核','details':[]}
    base=save(report,output)
    for i,case in enumerate(CASES,1):
        print(f"\n[{i}/10] {case['id']} {case['question']}",flush=True)
        start=perf_counter()
        try:
            state=workflow.invoke({'question':case['question'],'attempts':0,'error':''},
                                  config={'recursion_limit':20})
        except Exception as exc:
            # Avoid copying request headers or credentials from exception text.
            state={'status':'exception','answer':'执行异常：'+type(exc).__name__}
        check,reason=grade(case,state,expected.get(case['id']))
        report['details'].append({**case,'expected_rows':expected.get(case['id']),
            'check':check,'reason':reason,'status':state.get('status'),
            'sql':state.get('sql',''),'actual_rows':(state.get('result') or {}).get('rows'),
            'answer':state.get('answer',''),'attempts':state.get('attempts',0),
            'elapsed_seconds':round(perf_counter()-start,3),'human_verdict':'pending'})
        base=save(report,output)
        print('检查结果：'+check,flush=True)
        if state.get('status')=='exception':
            print('发生运行异常，已保存当前报告并停止，避免继续重复请求。',flush=True)
            break
    print('\n验收摘要：'+json.dumps(report['summary'],ensure_ascii=False),flush=True)
    print(f'可读报告：{base.with_suffix(".md")}\n完整数据：{base.with_suffix(".json")}',flush=True)


if __name__=='__main__':
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    main()
