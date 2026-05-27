#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
同花顺数据中心 - 涨停股票池采集脚本（市场类型精确补齐代码）
"""

import time
import random
import json
import csv
from datetime import datetime
from typing import Dict, List, Optional, Any
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


# ==================== 配置区 ====================
BASE_URL = "https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool"
REQUEST_TIMEOUT = 15
MAX_RETRIES = 3
RETRY_BACKOFF = 1
REQUEST_DELAY_MIN = 1
REQUEST_DELAY_MAX = 3

DEFAULT_FIELDS = "199112,10,9001,330323,330324,330325,9002,330329,133971,133970,1968584,3475914,9003,9004"
DEFAULT_FILTER = "HS,GEM2STAR"
DEFAULT_ORDER_FIELD = "330324"
DEFAULT_ORDER_TYPE = "0"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Referer": "https://data.10jqka.com.cn/",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

# 字段中英文映射
FIELD_MAP_CN = {
    "change_rate": "涨跌幅(%)",
    "change_tag": "涨跌标记",
    "code": "股票代码",
    "currency_value": "流通市值(元)",
    "first_limit_up_time": "首次涨停时间",
    "high_days": "连板天数",
    "high_days_value": "连板数值编码",
    "is_again_limit": "是否再次涨停",
    "is_new": "是否新股",
    "last_limit_up_time": "最后涨停时间",
    "latest": "最新价(元)",
    "limit_up_suc_rate": "涨停封板率",
    "limit_up_type": "涨停类型",
    "market_id": "市场ID",
    "market_type": "市场类型",
    "name": "股票名称",
    "open_num": "打开次数",
    "order_amount": "封单额(元)",
    "order_volume": "封单量(股)",
    "reason_type": "涨停原因",
    "time_preview": "分时预览数据",
    "turnover_rate": "换手率(%)",
}
EN_TO_CN = FIELD_MAP_CN


# ==================== 工具函数 ====================
def get_timestamp() -> str:
    return str(int(time.time() * 1000))


def create_session() -> requests.Session:
    session = requests.Session()
    retry_strategy = Retry(
        total=MAX_RETRIES,
        backoff_factor=RETRY_BACKOFF,
        status_forcelist=[500, 502, 503, 504],
        allowed_methods=["GET"]
    )
    adapter = HTTPAdapter(max_retries=retry_strategy)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    session.headers.update(HEADERS)
    return session


def random_delay():
    time.sleep(random.uniform(REQUEST_DELAY_MIN, REQUEST_DELAY_MAX))


def normalize_stock_code(code: Any, market_type: str = "") -> str:
    """
    根据市场类型补齐股票代码为6位
    创业板 (GEM): 保留前两位30，后四位右补零 (如 3004 -> 300004)
    其他 (HS/STAR/北交所等): 左补零到6位 (如 3004 -> 003004)
    """
    code_str = str(code).strip()
    if len(code_str) == 6:
        return code_str

    market_upper = market_type.upper()
    if 'GEM' in market_upper:   # 创业板
        if len(code_str) >= 2:
            prefix = code_str[:2]   # 应该是 "30"
            suffix = code_str[2:]
            return prefix + suffix.zfill(4)
        else:
            return code_str.zfill(6)
    else:   # 沪深主板(HS)、科创板(STAR)、北交所等
        return code_str.zfill(6)


def clean_record(record: Dict) -> Dict:
    """清洗记录：补齐股票代码"""
    if "code" in record:
        market_type = record.get("market_type", "")
        record["code"] = normalize_stock_code(record["code"], market_type)
    return record


def fetch_page(session: requests.Session, date_str: str, page: int, limit: int = 15) -> Optional[Dict]:
    params = {
        "page": page,
        "limit": limit,
        "field": DEFAULT_FIELDS,
        "filter": DEFAULT_FILTER,
        "date": date_str,
        "order_field": DEFAULT_ORDER_FIELD,
        "order_type": DEFAULT_ORDER_TYPE,
        "_": get_timestamp()
    }
    try:
        resp = session.get(BASE_URL, params=params, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
        if data.get("status_code") == 0:
            return data
        else:
            print(f"[警告] 日期{date_str} 第{page}页状态异常: {data.get('status_code')}")
            return None
    except Exception as e:
        print(f"[错误] 日期{date_str} 第{page}页请求失败: {e}")
        return None


def fetch_all_pages_for_date(date_str: str, limit_per_page: int = 15) -> List[Dict]:
    session = create_session()
    all_records = []

    first_page = fetch_page(session, date_str, page=1, limit=limit_per_page)
    if not first_page:
        print(f"[失败] 无法获取 {date_str} 的第一页数据")
        return []

    page_info = first_page.get("data", {}).get("page", {})
    total_records = page_info.get("total", 0)
    if total_records == 0:
        print(f"[提示] 日期 {date_str} 无涨停数据")
        return []

    for rec in first_page.get("data", {}).get("info", []):
        all_records.append(clean_record(rec))

    total_pages = (total_records + limit_per_page - 1) // limit_per_page
    print(f"[信息] 日期 {date_str} 共 {total_records} 条记录，{total_pages} 页")

    for page in range(2, total_pages + 1):
        random_delay()
        print(f"[进度] 正在抓取第 {page}/{total_pages} 页...")
        resp_data = fetch_page(session, date_str, page=page, limit=limit_per_page)
        if resp_data and resp_data.get("data", {}).get("info"):
            for rec in resp_data["data"]["info"]:
                all_records.append(clean_record(rec))
        else:
            print(f"[警告] 第 {page} 页无有效数据")

    print(f"[完成] 共抓取 {len(all_records)} 条记录")
    return all_records


def save_to_json(data: List[Dict], filename: str):
    with open(filename, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"[导出] JSON 文件: {filename}")


def save_to_csv(data: List[Dict], filename: str):
    if not data:
        print("[警告] 无数据，CSV未生成")
        return
    all_en_keys = sorted(set().union(*[row.keys() for row in data]))
    cn_fieldnames = [EN_TO_CN.get(k, k) for k in all_en_keys]
    rows_cn = [{EN_TO_CN.get(k, k): v for k, v in row.items()} for row in data]
    with open(filename, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=cn_fieldnames)
        writer.writeheader()
        writer.writerows(rows_cn)
    print(f"[导出] CSV 文件: {filename} (表头中文，代码已按市场补齐)")


def parse_date_input(date_input: str) -> str:
    cleaned = date_input.strip().replace("-", "").replace("/", "").replace(".", "")
    if len(cleaned) == 8 and cleaned.isdigit():
        return cleaned
    for fmt in ["%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y%m%d"]:
        try:
            dt = datetime.strptime(date_input.strip(), fmt)
            return dt.strftime("%Y%m%d")
        except ValueError:
            continue
    raise ValueError(f"无法解析日期: {date_input}，请使用 YYYYMMDD 或 YYYY-MM-DD 格式")


def main():
    print("=" * 50)
    print("同花顺涨停数据采集（市场类型精确补齐代码）")
    print("=" * 50)
    date_input = input("请输入要采集的日期 (例: 20260526 或 2026-05-26): ").strip()
    try:
        target_date = parse_date_input(date_input)
    except ValueError as e:
        print(f"[错误] {e}")
        return

    print(f"\n[开始] 抓取日期: {target_date}")
    records = fetch_all_pages_for_date(target_date)

    if not records:
        print("[结束] 无数据，退出")
        return

    save_to_json(records, f"limitup_{target_date}.json")
    save_to_csv(records, f"limitup_{target_date}.csv")
    print("\n[全部完成]")


if __name__ == "__main__":
    main()