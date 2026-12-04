#!/usr/bin/env python3
"""把 LAB-662 分袋核对台账写入 workbench.sqlite3（与后端同一数据库）。

后端通用字段只覆盖档案标准列；本脚本在不破坏既有记录的前提下，为
LAB-662-A/B/C 土样与 A 的测年登记追加结构化核对字段、处理时间线，
并把 B/C 的处置状态置为业务结论状态（退回补封 / 回执待核）。

用法：python3 -I lab662_ledger.py /workspace/backend/runtime/workbench.sqlite3
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

DB_PATH = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(
    "/workspace/backend/runtime/workbench.sqlite3"
)
TODAY = "2026-12-04"
BATCH = "LAB-662"
RECEIVER = "LAB-662原接收测年实验室"

BATCH_CONTEXT = {
    "批次编号": BATCH,
    "批次类型": "同一测年批次（批量送检）",
    "同批样袋": ["LAB-662-A", "LAB-662-B", "LAB-662-C"],
    "预约批次范围": "原批预约含 A/B/C 三只分袋",
    "实收范围冲突核对": "分袋签收单显示实验室仅对 A 实签受理；B 封条破损未正常受理；C 处理期间回执中断未确认",
    "交接依据": "分袋送检签收单（逐袋核对，不使用合并交接记录）",
    "禁止补量规则": "核销用量只对应各自样袋与实际受理量；不得用同编号 LAB-662 的另一探方留样补量",
    "核对日期": TODAY,
}

BAG_LEDGER = {
    "A": {
        "签收结论": "实验室实签（签收有效）",
        "实际接收方": RECEIVER,
        "封条状态": "完好",
        "回执状态": "已实签确认",
        "实际受理量_克": 10,
        "本次实扣核销_克": 10,
        "累计扣量次数": 1,
        "扣量规则": "已实签 A 袋每次只扣一次 10 克；接口重放/重复操作不得二次扣量",
        "能否进入检测": "是：实签受理成立，已在测年端登记检测（dating_test#19，已送检）",
        "当前处置": "A 的实际签收已送达并确认，进入原批检测流程",
        "处理时间线": [
            f"{TODAY} 同次送达 LAB-662 批次 A/B/C 三袋，此前无分袋交接记录",
            f"{TODAY} 依分袋送检签收单核对：A 袋被{RECEIVER}实签，封条完好",
            f"{TODAY} 按实际受理量核销 A 袋 10 克，仅扣一次",
            f"{TODAY} 测年端登记 LAB-662-A 检测并执行送检测试，状态=已送检",
        ],
        "继续核回执责任方": "无：A 回执已实签闭环",
        "status": "已送检",
        "pending": True,
        "abnormal": False,
    },
    "B": {
        "签收结论": "封条破损，签收异常、未完成正常受理",
        "实际接收方": RECEIVER,
        "封条状态": "破损",
        "回执状态": "无有效签收回执（封损当场异常）",
        "实际受理量_克": 0,
        "本次实扣核销_克": 0,
        "累计扣量次数": 0,
        "扣量规则": "未受理不核销；严禁按预约量或他探方同编号留样估扣补量",
        "能否进入检测": "否：须退回补封并复验签收后，方可在原批继续下一轮",
        "当前处置": "B 袋退回送样方补封、重建分袋交接记录；补封后核到原接收方",
        "处理时间线": [
            f"{TODAY} 同次送达 LAB-662 批次 A/B/C 三袋",
            f"{TODAY} 依分袋送检签收单核对：B 袋封条破损，实验室未正常受理",
            f"{TODAY} 作出处置：B 退回送样方补封（状态=退回补封，异常挂账）",
            "待办：送样方补封 -> 原接收实验室复验新封条并重新签收 -> 原批 LAB-662 下一轮受理",
        ],
        "继续核回执责任方": "送样/取样方负责退回补封；"
        f"{RECEIVER}（原接收方）负责补封后复验封条与重新签收",
        "status": "退回补封",
        "pending": True,
        "abnormal": True,
    },
    "C": {
        "签收结论": "袋已进入实验室处理，但回执中断、超时未确认",
        "实际接收方": RECEIVER,
        "封条状态": "处理中未见封条异常记录",
        "回执状态": "中断/超时未确认；中断旧回包已丢弃，不作为完成凭证",
        "实际受理量_克": None,
        "本次实扣核销_克": 0,
        "累计扣量次数": 0,
        "扣量规则": "回执未确认不算完成检测、暂不核销；待核实本袋实际受理量后按实扣，禁止假计或补量",
        "能否进入检测": "否：回执确认前不得判定进入/完成检测，不得登记结果或确认年代",
        "当前处置": "丢弃 C 的中断回包；向原接收实验室追回回执并在原批核查处理过程",
        "处理时间线": [
            f"{TODAY} 同次送达 LAB-662 批次 A/B/C 三袋",
            f"{TODAY} 依分袋送检签收单核对：C 袋在{RECEIVER}处理期间回执中断",
            f"{TODAY} 回执超时，丢弃中断旧回包（不假计完成）",
            "待办：原接收实验室找回/补推 C 回执与原批处理记录；确认实际受理量后再定检测与核销",
        ],
        "继续核回执责任方": f"{RECEIVER}（C 的原处理/接收方、测年业务接口侧）继续核回执；送检方配合提供交接凭据",
        "status": "回执待核",
        "pending": True,
        "abnormal": True,
    },
}


def load_module(db: sqlite3.Connection, module: str) -> list[dict]:
    row = db.execute("SELECT records FROM modules WHERE name=?", (module,)).fetchone()
    if row is None:
        raise SystemExit(f"模块 {module} 不存在")
    return json.loads(row[0])


def save_module(db: sqlite3.Connection, module: str, rows: list[dict]) -> None:
    db.execute(
        "UPDATE modules SET records=? WHERE name=?",
        (json.dumps(rows, ensure_ascii=False), module),
    )


def main() -> None:
    if not DB_PATH.exists():
        raise SystemExit(f"数据库不存在：{DB_PATH}")
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.execute("PRAGMA busy_timeout=10000")
    try:
        with db:  # 事务
            soils = load_module(db, "soil_sample_tag")
            for row in soils:
                code = str(row.get("样品编号", ""))
                for bag in "ABC":
                    if code == f"{BATCH}-{bag}":
                        ledger = BAG_LEDGER[bag]
                        status = ledger.pop("status")
                        pending = ledger.pop("pending")
                        abnormal = ledger.pop("abnormal")
                        row.update(BATCH_CONTEXT)
                        row.update(ledger)
                        row["status"] = status
                        row["pending"] = pending
                        row["abnormal"] = abnormal
                        print(f"[ledger] soil {code} -> status={status} 实扣={ledger['本次实扣核销_克']}g")
                        # 还原键供后续打印（pop 已从 ledger 移除，不影响 row）
                        ledger["status"] = status
                        ledger["pending"] = pending
                        ledger["abnormal"] = abnormal

            datings = load_module(db, "dating_test")
            for row in datings:
                if row.get("送检样品") == f"{BATCH}-A":
                    row.update({
                        "批次编号": BATCH,
                        "分袋编号": "A",
                        "签收依据": "分袋送检签收单",
                        "签收状态": "实验室实签",
                        "关联土样编号": f"{BATCH}-A",
                        "关联土样id": 19,
                        "实际受理量_克": 10,
                        "实扣核销_克": 10,
                        "扣量次数": 1,
                        "检测登记": "已在测年端登记并送检测试（已送检）",
                        "完成判定": "尚无结果，不得标记已出结果/已确认",
                        "核对日期": TODAY,
                    })
                    print(f"[ledger] dating#{row['id']} {row['送检样品']} -> 实扣10g/1次")

            save_module(db, "soil_sample_tag", soils)
            save_module(db, "dating_test", datings)
    finally:
        db.close()
    print("LEDGER WRITTEN:", DB_PATH)


if __name__ == "__main__":
    main()
