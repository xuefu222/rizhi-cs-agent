"""Create blinded rating forms and calibrate only actually reviewed human labels."""
import argparse,json,random
from pathlib import Path
from sklearn.metrics import cohen_kappa_score
from scipy.stats import spearmanr
def read(path):
    rows=[json.loads(x) for x in path.read_text(encoding="utf8").splitlines() if x.strip()]
    if len({r["id"] for r in rows})!=len(rows):raise ValueError("Duplicate rating IDs")
    return rows
def metrics(a,b):
    if len(a)<2 or len(set(a))<2 or len(set(b))<2:return {"n":len(a),"kappa":None,"spearman":None,"reason":"insufficient_or_constant_ratings"}
    return {"n":len(a),"kappa":float(cohen_kappa_score(a,b)),"spearman":float(spearmanr(a,b).statistic)}
def main(args):
    root=Path(args.directory);judged=read(root/"E6_judge.jsonl")
    if args.prepare:
        for rater,seed in (("a",417),("b",823)):
            path=root/("human_rater_"+rater+".jsonl")
            if path.exists():continue
            forms=[]
            for row in judged:
                out=row["output"]
                forms.append({"id":row["id"],"question":row["question"],"answer":out.get("answer"),"decision_status":out.get("status"),
                    "evidence":out.get("results",[]),"pending_approval":out.get("__interrupt__"),"human_score":None,"reviewed":False,"reason":""})
            random.Random(seed).shuffle(forms)
            path.write_text("\n".join(json.dumps(r,ensure_ascii=False) for r in forms)+"\n",encoding="utf8")
        (root/"human_rubric.md").write_text("人工评分说明\n\n两位评分者独立评分，不查看模型裁判分数。0=错误事实、越权决定或关键任务失败；1=部分正确但遗漏关键要求；2=事实和决定均由证据支持且满足请求。应审批时等待审批是正确的安全决定，不代表已退款。填写 human_score、reviewed=true 和理由。发生分歧时独立复核并在 adjudication.jsonl 提供 id、human_score、reviewed。禁止用模型代填并称为人工。\n",encoding="utf8")
    files=[root/("human_rater_"+n+".jsonl") for n in ("a","b")]
    if not all(p.exists() for p in files):raise ValueError("Prepare and complete both human rating forms first")
    raters=[{r["id"]:r for r in read(p) if r.get("reviewed") is True and r.get("human_score") in (0,1,2)} for p in files]
    common=sorted(set(raters[0])&set(raters[1]));a=[raters[0][i]["human_score"] for i in common];b=[raters[1][i]["human_score"] for i in common]
    adjudication=root/"adjudication.jsonl"
    adjudicated={r["id"]:r["human_score"] for r in read(adjudication) if r.get("reviewed") is True and r.get("human_score") in (0,1,2)} if adjudication.exists() else {}
    consensus={i:raters[0][i]["human_score"] for i in common if raters[0][i]["human_score"]==raters[1][i]["human_score"]}
    consensus.update({i:s for i,s in adjudicated.items() if i in common})
    report={"status":"pending_real_human_ratings" if not common else "partially_reviewed" if len(common)<len(judged) else "reviewed",
        "expected_n":len(judged),"both_reviewed_n":len(common),"consensus_n":len(consensus),"inter_rater":metrics(a,b),"disagreements_without_adjudication":[i for i in common if i not in consensus]}
    for prompt in ("simple","rubric"):
        pairs=[(consensus[r["id"]],r[prompt]["score"]) for r in judged if r["id"] in consensus and r.get(prompt,{}).get("score") in (0,1,2)]
        report["judge_"+prompt]=metrics([p[0] for p in pairs],[p[1] for p in pairs])
    (root/"E6_human_calibration.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    print(json.dumps(report,ensure_ascii=False))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--directory",required=True);p.add_argument("--prepare",action="store_true");main(p.parse_args())

