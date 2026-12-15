"""Build graphs and a printable nine-section report from one completed experiment."""
import argparse
import base64
import csv
import html
import statistics
from collections import defaultdict
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

TOOLS = ["s3fs", "goofys", "api"]
ROOT = Path(__file__).resolve().parents[1]


def records(path):
    with path.open(encoding="utf8", newline="") as f:
        return list(csv.DictReader(f))


def percentile(values, p):
    if not values:
        return float("nan")
    seq = sorted(values)
    pos = (len(seq)-1)*p/100
    lo = int(pos)
    return seq[lo] + (seq[min(lo+1,len(seq)-1)]-seq[lo])*(pos-lo)


def table(headers, rows):
    def cells(tag, values):
        return "<tr>"+"".join(f"<{tag}>{html.escape(str(v))}</{tag}>" for v in values)+"</tr>"
    return "<table>"+cells("th",headers)+"".join(cells("td",r) for r in rows)+"</table>"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    out = args.out
    if not (out/"COMPLETE").exists():
        parser.error("experiment is incomplete")
    ops, runs, integrity = [records(out/name) for name in ("operations.csv","runs.csv","integrity.csv")]
    lat, rates, attempts, passed = defaultdict(list), defaultdict(list), defaultdict(int), defaultdict(int)
    for r in ops:
        k = tuple(r[c] for c in ("tool","workload","cache_state","concurrency","size_bytes","dataset"))
        attempts[k] += 1
        if int(r["success"]):
            passed[k] += 1
            lat[k].append(float(r["latency_ms"]))
    for r in runs:
        k = tuple(r[c] for c in ("tool","workload","cache_state","concurrency","size_bytes","dataset"))
        if int(r["count"]) == int(r["successes"]):
            rates[k].append(float(r["mib_s" if r["workload"] in ("B1","B2") else "ops_s"]))
    summary = []
    for k in sorted(attempts):
        summary.append([*k, attempts[k], passed[k],
                        *(round(percentile(lat[k],p),3) for p in (50,95,99)),
                        round(statistics.median(rates[k]),3) if rates[k] else ""])
    with (out/"summary.csv").open("w", newline="") as f:
        writer=csv.writer(f)
        writer.writerow("tool workload cache_state concurrency size_bytes dataset attempts ok p50_ms p95_ms p99_ms median_rate success_fraction".split())
        for row in summary:
            writer.writerow([*row, row[7]/row[6]])

    def plot(name, workloads, measures):
        groups = sorted({k[1:] for k in attempts if k[1] in workloads})
        fig, axes = plt.subplots(len(measures), 1, squeeze=False, figsize=(max(9,len(groups)*.95),3.5*len(measures)))
        for ax, (metric, unit) in zip(axes[:,0], measures):
            for j,tool in enumerate(TOOLS):
                vals=[]
                for group in groups:
                    k=(tool,*group)
                    vals.append(percentile(lat[k],metric) if metric else
                                statistics.median(rates[k]) if rates[k] else float("nan"))
                ax.bar([i+(j-1)*.25 for i in range(len(groups))],vals,.24,label=tool)
            ax.set_ylabel(unit)
            ax.set_xticks(range(len(groups)),[f"{w} {s}\nc={c}, {int(b)//1024} KiB\nn={d}" for w,s,c,b,d in groups],fontsize=8)
            ax.legend(ncol=3)
            ax.grid(axis="y",alpha=.2)
        fig.tight_layout()
        fig.savefig(out/(name+".svg"))
        plt.close(fig)
    plot("sequential", {"B1","B2"}, [(0,"MiB/s")])
    plot("small", {"B3","B4"}, [(p,f"p{p}, ms") for p in (50,95,99)])
    plot("random", {"B5"}, [(95,"p95, ms"),(0,"operations/s")])
    compat=[]
    for t in TOOLS:
        for w in ("B6","B7"):
            subset=[r for r in ops if r["tool"]==t and r["workload"]==w]
            ok=sum(int(r["success"]) for r in subset)
            errors=sorted({r["error"] for r in subset if r["error"]})
            bad = w=="B6" and any(r["verification"]!="ok" for r in integrity if r["tool"]==t)
            if bad:
                status="Нарушена целостность"
            elif subset and ok==len(subset):
                status="Эмулируется клиентом" if t!="api" else "Поддерживается"
            elif subset and all(r["status"]=="unsupported" for r in subset):
                status="Недоступно"
            else:
                status="Ошибка / частичный успех"
            network = ""
            if w=="B7":
                by_workers = []
                for workers in ("1", "4"):
                    group = [r for r in runs if r["tool"]==t and r["workload"]=="B7"
                             and r["concurrency"]==workers]
                    if group:
                        requests = sum(int(r["s3_requests"]) for r in group)
                        lists = sum(int(r["count"]) for r in group)
                        by_workers.append(f"{requests / lists:.2f}")
                network = " / ".join(by_workers)
            compat.append([t,w,status,f"{ok}/{len(subset)}",network," | ".join(errors)[:220]])
    matrix=table(["Клиент","Опыт","Семантика","Успех","Запросов на список (1 / 4 потока)","Ошибка"],compat)

    def observations(workload):
        selected=[r for r in summary if r[1]==workload and r[3]=="1"]
        return table(["Клиент","Кэш","Размер, КиБ","Набор","p95, мс","Скорость¹"],
                     [[r[0],r[2],int(r[4])//1024,r[5],r[9],r[11]] for r in selected])
    environment=(out/"environment.txt").read_text()
    if (out/"minio-version.txt").exists():
        environment += (out/"minio-version.txt").read_text()
    env=html.escape(environment)
    evidence = out.parent/"sync-cost.csv"
    sync_table = "Таблица локального сравнения появится после запуска tests/sync_cost.py по инструкции."
    if evidence.exists():
        sync_table=table(["Режим","Серия","Записей","p50, мс","p95, мс"],
                         [[r[c] for c in ("mode","round","writes","p50_ms","p95_ms")] for r in records(evidence)])
    schema=(ROOT/"architecture/storage.svg").read_text(encoding="utf8")
    doc=(ROOT/"report/template.html").read_text(encoding="utf8")
    # Keep the exported report usable when copied or opened on its own.
    for chart in ("sequential.svg", "small.svg", "random.svg"):
        encoded = base64.b64encode((out/chart).read_bytes()).decode("ascii")
        doc = doc.replace(f'src="{chart}"', f'src="data:image/svg+xml;base64,{encoded}"')
    decision = []
    for tool in TOOLS:
        matches = [r for r in summary if r[0]==tool and r[1]=="B4" and r[3]=="1" and r[7] > 0]
        if matches:
            row = max(matches, key=lambda r: int(r[5]))
            decision.append(f"{tool}: {row[9]} мс")
    small_evidence = ", ".join(decision) or "нет успешных операций"
    architecture = (f"B4, p95 мелкого чтения одним потоком: {small_evidence}. "
                    "Эти задержки входят в бюджет 100 мс вместе с авторизацией и передачей ответа. "
                    "Если бюджет исчерпан, приоритет получает SSD-кэш. "
                    "Для публикации новой версии выбран отдельный PUT с переключением указателя. "
                    "Возможность замены части объекта на этом стенде показана в B6: " +
                    ", ".join(f"{row[0]} — {row[2]}" for row in compat if row[1]=="B6") + ".")
    ratios = []
    for tool in TOOLS:
        pair = {r[2]:r[11] for r in summary if r[0]==tool and r[1]=="B2" and r[3]=="1"
                and r[4]=="67108864" and r[11]}
        if pair.get("cold") and pair.get("warm"):
            ratios.append(f"{tool} ×{pair['warm']/pair['cold']:.2f}")
    comparison = "Отношение повторной скорости к первой для 64 МиБ в один поток — " + ", ".join(ratios) + "." if ratios else "Сокращённый прогон без пары измерений 64 МиБ."
    replacements={"RATIOS":comparison, "ENV":env, "SYNC":sync_table, "DECISION":html.escape(architecture), "SEQ":observations("B2"), "SMALL":observations("B4"),
                  "RANDOM":observations("B5"), "MATRIX":matrix, "SCHEMA":schema,
                  "CACHE":str(max((int(r["cache_peak_sample_bytes"]) for r in runs if r["cache_peak_sample_bytes"]), default=0))}
    for name,value in replacements.items():
        doc=doc.replace("{{"+name+"}}",value)
    (out/"report.html").write_text(doc,encoding="utf8")


if __name__ == "__main__":
    main()

