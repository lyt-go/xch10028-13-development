#!/usr/bin/env python3
"""LAB-662 处置结论校验：通过运行中的业务接口核对三袋准入、扣量与测年登记。"""
from __future__ import annotations

import json
import sys
import urllib.request

BASE = "http://127.0.0.1:8000/api"
FAILURES: list[str] = []


def get(path: str) -> dict:
    with urllib.request.urlopen(BASE + path, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def check(name: str, condition: bool, detail: str = "") -> None:
    print(("PASS" if condition else "FAIL"), "-", name, ("| " + detail if detail else ""))
    if not condition:
        FAILURES.append(name)


def main() -> int:
    health = get("/health")
    check("后端健康", health.get("ok") is True and health.get("modules") == 18, str(health))

    soil = {r["样品编号"]: r for r in get("/soil_sample_tag?keyword=LAB-662&size=50")["items"]}
    dating = {r["送检样品"]: r for r in get("/dating_test?keyword=LAB-662&size=50")["items"]}

    check("三袋分袋档案齐全", set(soil) == {"LAB-662-A", "LAB-662-B", "LAB-662-C"}, str(sorted(soil)))
    check("测年端仅登记 A 一袋", set(dating) == {"LAB-662-A"}, str(sorted(dating)))

    a, b, c = soil["LAB-662-A"], soil["LAB-662-B"], soil["LAB-662-C"]
    check("A 实验室实签且状态已送检", a.get("签收结论", "").startswith("实验室实签") and a["status"] == "已送检",
          f"status={a['status']}, 签收={a.get('签收结论')}")
    check("A 实扣 10 克且仅一次", a.get("本次实扣核销_克") == 10 and a.get("累计扣量次数") == 1
          and a.get("实际受理量_克") == 10,
          f"实扣={a.get('本次实扣核销_克')}, 次数={a.get('累计扣量次数')}")
    check("A 准入检测=是", str(a.get("能否进入检测", "")).startswith("是"), a.get("能否进入检测", ""))

    check("B 封条破损且退回补封", b.get("封条状态") == "破损" and b["status"] == "退回补封" and b.get("abnormal") is True,
          f"status={b['status']}, 封条={b.get('封条状态')}, abnormal={b.get('abnormal')}")
    check("B 不扣量", b.get("本次实扣核销_克") == 0 and b.get("累计扣量次数") == 0,
          f"实扣={b.get('本次实扣核销_克')}, 次数={b.get('累计扣量次数')}")
    check("B 责任方含送样方补封与原接收实验室复验",
          "送样" in b.get("继续核回执责任方", "") and "原接收" in b.get("继续核回执责任方", ""),
          b.get("继续核回执责任方", ""))

    check("C 回执中断未确认且状态回执待核", "中断" in c.get("回执状态", "") and c["status"] == "回执待核"
          and c.get("abnormal") is True and "丢弃" in c.get("回执状态", ""),
          f"status={c['status']}, 回执={c.get('回执状态')}")
    check("C 暂不核销（实扣 0、受理量待核 None）",
          c.get("本次实扣核销_克") == 0 and c.get("累计扣量次数") == 0 and c.get("实际受理量_克") is None,
          f"实扣={c.get('本次实扣核销_克')}, 受理量={c.get('实际受理量_克')}")
    check("C 核回执责任方为原接收实验室", "原接收" in c.get("继续核回执责任方", ""), c.get("继续核回执责任方", ""))

    da = dating["LAB-662-A"]
    check("A 测年登记已送检且无结果（未假计完成）", da["status"] == "已送检" and da.get("扣量次数") == 1,
          f"dating#{da['id']} status={da['status']}")
    pipe = get("/sample-dating/19")
    check("A 测年链路关联正确且 has_result=False",
          pipe["ok"] and pipe["sample"]["样品编号"] == "LAB-662-A" and pipe["has_result"] is False
          and len(pipe["dating_tests"]) == 1,
          f"has_result={pipe['has_result']}, tests={len(pipe['dating_tests'])}")

    # 全库不得出现 B/C 的测年登记（防止把未准入袋登记成检测/完成）
    all_dating = get("/dating_test?size=200")["items"]
    bc_dating = [r["id"] for r in all_dating if r.get("送检样品") in ("LAB-662-B", "LAB-662-C")]
    check("B/C 无测年登记", not bc_dating, f"ids={bc_dating}")

    print()
    if FAILURES:
        print(f"校验未通过 {len(FAILURES)} 项：{FAILURES}")
        return 1
    print("全部校验通过：A 准入并扣 10g 一次；B 退回补封 0 扣；C 回执待核 0 扣；核回执责任方已明确。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
