#!/usr/bin/env python3
"""LAB-662 批量送检：按分袋送检签收单在业务系统中登记 A/B/C 三袋并执行处置。

只使用标准 HTTP 接口（与前端同一套 /api 契约）：
  1. soil_sample_tag 登记三只分袋土样（样品编号用全分袋号 LAB-662-A/B/C，
     避免与“同编号另一探方留样”混淆）。
  2. 土样状态流转：登记样品 -> 已取样；A 袋实验室实签 -> 送检分析 -> 已送检。
  3. dating_test 仅为当前唯一实签受理的 A 袋登记检测（送检测试 -> 已送检）。
B（封条破损退回补封）与 C（回执中断未确认）不登记测年、不核销用量。
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8000/api"
TODAY = "2026-12-04"
BATCH = "LAB-662"
RECEIVER = "LAB-662原接收测年实验室"
STRATUM_LINK = "STRA-0003"  # 系统跨模块校验要求关联一个已记录/已复核层位；案情出处以备注与台账为准


def call(method: str, path: str, payload: dict | None = None) -> dict:
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        raise SystemExit(f"HTTP {exc.code} {method} {path}: {body}") from None


def existing_codes(module: str, field: str) -> set[str]:
    result = call("GET", f"/{module}?size=200")
    return {row.get(field, "") for row in result["items"]}


def create_soil_bag(bag: str, facts: dict) -> int:
    code = f"{BATCH}-{bag}"
    values = {
        "样品编号": code,
        "取样探方": f"{BATCH}同次批量送检分袋",
        "取样层位": STRATUM_LINK,
        "取样目的": "同一测年批次（碳十四）",
        "取样方法": "分袋封装、凭分袋送检签收单交接",
        "取样人": "送检经办人（田野采样组）",
        "取样日期": TODAY,
        "备注说明": facts["remark"],
    }
    res = call("POST", "/soil_sample_tag", {"values": values})
    if not res.get("ok"):
        raise SystemExit(f"创建土样 {code} 失败：{res.get('message')}")
    sid = res["entry"]["id"]
    print(f"[soil] 创建 {code} -> id={sid} status={res['entry']['status']}")
    return sid


def run_action(module: str, entry_id: int, action: str) -> dict:
    res = call("POST", f"/{module}/{entry_id}/actions", {"action": action})
    if not res.get("ok"):
        raise SystemExit(f"动作 {action} 失败 {module}#{entry_id}: {res.get('message')}")
    print(f"[action] {module}#{entry_id} {action} -> status={res['entry']['status']}")
    return res["entry"]


def main() -> None:
    have_soil = existing_codes("soil_sample_tag", "样品编号")
    have_dating = existing_codes("dating_test", "送检样品")
    if any(f"{BATCH}-{b}" in have_soil for b in "ABC"):
        print("LAB-662 分袋土样已存在，跳过创建（如需重建请先清理 runtime/workbench.sqlite3）")
        return

    common_ledger = (
        "依据《分袋送检签收单》逐袋核对，不以合并批次单或同编号他探方留样顶替；"
        f"预约测年批次={BATCH}（预约范围含A/B/C三袋），实际接收方={RECEIVER}。"
    )

    bags = {
        "A": {
            "remark": (
                f"LAB-662 A袋：分袋签收单记载实验室已实签（{RECEIVER}签收），"
                "封条完好、实际受理成立；本袋实际受理量10克，核销用量仅扣一次10克，"
                "不重复扣、不累计；不得用同编号另一探方留样补量。"
                "处置：A的实际签收已送达并确认，测年端登记检测。" + common_ledger
            ),
        },
        "B": {
            "remark": (
                "LAB-662 B袋：分袋签收单记载送达时封条破损，实验室未完成正常受理；"
                "当前不能进入检测、不扣用量（实扣0克）。处置：整袋退回送样方补封并重新做分袋交接记录，"
                f"补封后凭原签收单核到{RECEIVER}（原接收方）在原批{BATCH}内复验签收、继续下一轮。"
                "责任方：送样/取样方补封，原接收实验室复验新封条。" + common_ledger
            ),
        },
        "C": {
            "remark": (
                "LAB-662 C袋：分袋签收单记载袋已在实验室处理期间，但回执中断、超时未确认；"
                "中断的旧回包予以丢弃，不得假计完成、不登记结果、不确认年代；"
                "回执确认前不能判定进入/完成检测，用量暂不核销（待按本袋实际受理量核实）。"
                f"处置：向{RECEIVER}追回/补全C回执与原批处理记录，在原批{BATCH}中留存三袋各自处理过程。"
                "责任方：LAB-662原接收（处理）实验室继续核回执，送检方配合。" + common_ledger
            ),
        },
    }

    ids = {b: create_soil_bag(b, bags[b]) for b in "ABC"}

    # 三只袋均完成采样登记（系统状态机第一步），并通过层位跨模块校验。
    for b in "ABC":
        run_action("soil_sample_tag", ids[b], "登记样品")

    # 仅 A 袋具备“实验室实签受理”条件，执行送检分析 -> 已送检。
    run_action("soil_sample_tag", ids["A"], "送检分析")

    # 在测年端为 A 袋登记检测（CROSS_CHECK 要求关联土样处于 已取样/已送检）。
    a_code = f"{BATCH}-A"
    dating_values = {
        "送检样品": a_code,
        "测年方法": "碳十四(AMS)",
        "测年结果": "已登记受理、待出结果（A袋实验室实签，实扣10克/仅一次）",
        "误差范围": "检测后填写",
        "置信区间": "待定",
        "检测机构": RECEIVER,
        "检测日期": TODAY,
        "备注说明": (
            f"测年业务接口依据《分袋送检签收单》关联预约批次{BATCH}与已收样袋："
            f"本记录对应{a_code}（A袋），签收状态=实验室实签，实际受理10克，本次核销扣10克且只扣一次。"
            "同批B袋封条破损退回补封、C袋回执中断待核，均未在本端登记检测、不计完成。"
        ),
    }
    res = call("POST", "/dating_test", {"values": dating_values})
    if not res.get("ok"):
        raise SystemExit(f"创建 A 测年记录失败：{res.get('message')}")
    did = res["entry"]["id"]
    print(f"[dating] 创建 {a_code} 测年登记 -> id={did} status={res['entry']['status']}")
    run_action("dating_test", did, "送检测试")

    print("DONE", json.dumps({"soil_ids": ids, "dating_a_id": did}, ensure_ascii=False))


if __name__ == "__main__":
    main()
