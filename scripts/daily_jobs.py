#!/usr/bin/env python3
"""每日抓取杭州 AI 相关岗位，生成日报并更新 README。

零第三方依赖，仅使用标准库。

用法：
    python3 scripts/daily_jobs.py            # 抓取 + 写报告 + 更新 README
    python3 scripts/daily_jobs.py --dry-run  # 只抓取并打印摘要，不写文件
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
REPORT_DIR = ROOT / "reports"
JOBS_FILE = DATA_DIR / "jobs.json"
README_FILE = ROOT / "README.md"

TZ = ZoneInfo("Asia/Shanghai")
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
README_START = "<!-- JOBS:START -->"
README_END = "<!-- JOBS:END -->"


# ---------- 抓取 ----------

def http_get_json(url: str, timeout: int = 25, retries: int = 2):
    last_error = None
    for attempt in range(retries + 1):
        try:
            request = urllib.request.Request(
                url, headers={"User-Agent": UA, "Accept": "application/json"}
            )
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8", "ignore"))
        except Exception as error:  # 网络抖动时重试
            last_error = error
            time.sleep(1 + attempt)
    raise RuntimeError(f"请求失败：{url}（{last_error}）")


def fetch_tencent(source: dict) -> list[dict]:
    """腾讯社招官网公开接口：按关键词分页拉取，地点在本地过滤。"""
    jobs: list[dict] = []
    page_size = source.get("page_size", 100)
    max_pages = source.get("max_pages", 8)
    for keyword in source.get("keywords", []):
        for page in range(1, max_pages + 1):
            params = {
                "timestamp": int(time.time() * 1000),
                "keyword": keyword,
                "pageIndex": page,
                "pageSize": page_size,
                "language": "zh-cn",
                "area": "cn",
            }
            url = f"{source['endpoint']}?{urllib.parse.urlencode(params)}"
            data = http_get_json(url)
            posts = (data.get("Data") or {}).get("Posts") or []
            if not posts:
                break
            for post in posts:
                jobs.append(
                    {
                        "source_id": source["id"],
                        "source_name": source["name"],
                        "external_id": str(post.get("PostId") or ""),
                        "title": (post.get("RecruitPostName") or "").strip(),
                        "company": " / ".join(
                            part
                            for part in (post.get("BGName"), post.get("ProductName"))
                            if part
                        ),
                        "location": (post.get("LocationName") or "").strip(),
                        "experience": (post.get("RequireWorkYearsName") or "").strip(),
                        "updated": (post.get("LastUpdateTime") or "").strip(),
                        "url": (post.get("PostURL") or "").strip(),
                        "description": (post.get("Responsibility") or "").strip(),
                    }
                )
            if len(posts) < page_size:
                break
            time.sleep(0.2)
    return jobs


FETCHERS = {"tencent_api": fetch_tencent}


# ---------- 匹配与打分 ----------

def contains_keyword(text: str, keyword: str) -> bool:
    """英文关键词按词边界匹配，避免 "AI" 命中 "email" 这类误判。"""
    if keyword.isascii():
        pattern = rf"(?<![A-Za-z0-9]){re.escape(keyword)}s?(?![A-Za-z0-9])"
        return re.search(pattern, text, re.IGNORECASE) is not None
    return keyword in text


def matched_keywords(text: str, keywords: list[str]) -> list[str]:
    return [keyword for keyword in keywords if contains_keyword(text, keyword)]


def in_target_location(job: dict, profile: dict) -> bool:
    text = job.get("location") or job.get("description", "")
    return any(city in text for city in profile["location"]["must_include"])


def evaluate(job: dict, profile: dict) -> dict | None:
    """返回带分数与命中信息的岗位；不相关返回 None。"""
    keywords = profile["keywords"]
    scoring = profile["scoring"]
    title = job["title"]
    description = job.get("description", "")

    if matched_keywords(title, keywords["exclude_in_title"]):
        return None

    title_ai = matched_keywords(title, keywords["ai"])
    desc_ai = matched_keywords(description, keywords["ai"])
    if not title_ai and not desc_ai:
        return None

    skills = matched_keywords(f"{title} {description}", keywords["skills"])

    place_text = f"{job.get('location', '')} {description}"
    priority_districts = matched_keywords(place_text, profile["location"]["priority_districts"])
    other_districts = matched_keywords(place_text, profile["location"]["other_districts"])

    experience = job.get("experience", "")
    exp_good = matched_keywords(experience, profile["experience"]["good"])
    exp_bad = matched_keywords(experience, profile["experience"]["bad"])

    score = min(len(title_ai) * scoring["title_ai_hit"], scoring["title_ai_cap"])
    score += min(len(desc_ai) * scoring["desc_ai_hit"], scoring["desc_ai_cap"])
    score += min(len(skills) * scoring["skill_hit"], scoring["skill_cap"])
    if priority_districts:
        score += scoring["priority_district"]
    elif other_districts:
        score += scoring["other_district"]
    if exp_good:
        score += scoring["experience_good"]
    if exp_bad:
        score += scoring["experience_bad"]

    if score < scoring["min_score"]:
        return None

    scored = dict(job)
    scored["score"] = score
    scored["hits"] = {
        "title_ai": title_ai,
        "desc_ai": desc_ai,
        "skills": skills,
        "districts": priority_districts or other_districts,
        "experience": exp_good or exp_bad,
    }
    return scored


def fingerprint(job: dict) -> str:
    base = job.get("external_id") or job.get("url") or job["title"]
    return hashlib.sha1(f"{job['source_id']}|{base}".encode("utf-8")).hexdigest()[:16]


# ---------- 输出 ----------

def cell(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).replace("|", "\\|").strip()


def job_table(jobs: list[dict]) -> list[str]:
    lines = [
        "| 岗位 | 公司/部门 | 地点 | 经验 | 更新 | 分数 | 命中关键词 | 链接 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for job in jobs:
        hits = job.get("hits", {})
        keywords = hits.get("skills") or hits.get("title_ai") or hits.get("desc_ai") or []
        lines.append(
            "| {title} | {company} | {location} | {experience} | {updated} | {score} | {keywords} | {link} |".format(
                title=cell(job["title"]),
                company=cell(job.get("company")),
                location=cell(job.get("location")),
                experience=cell(job.get("experience")),
                updated=cell(job.get("updated")),
                score=job.get("score", 0),
                keywords=cell("、".join(keywords[:6])),
                link=f"[查看]({job['url']})" if job.get("url") else "-",
            )
        )
    return lines


def render_report(today: str, run_time: str, source_stats: list[dict], matched_count: int,
                  new_jobs: list[dict], all_jobs: list[dict], profile: dict) -> str:
    top_n = profile["report"]["top_n"]
    lines = [
        f"# 杭州 AI 岗位日报 · {today}",
        "",
        f"- 抓取时间：{run_time}（Asia/Shanghai）",
        f"- 本次命中 {matched_count} 个岗位，其中今日新增 {len(new_jobs)} 个",
        f"- 累计命中 {len(all_jobs)} 个岗位",
        "",
        "## 数据源状态",
        "",
        "| 数据源 | 状态 | 抓取条数 | 杭州 | 命中 | 说明 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for stat in source_stats:
        lines.append(
            f"| {cell(stat['name'])} | {stat['status']} | {stat['fetched']} | "
            f"{stat['local']} | {stat['matched']} | {cell(stat['note'])} |"
        )

    lines += ["", "## 今日新增", ""]
    if new_jobs:
        lines += job_table(new_jobs[:top_n])
    else:
        lines.append("本次没有新增岗位。若数据源状态正常，说明暂无新的匹配岗位；若数据源报错，查看上表说明。")

    lines += ["", f"## 累计命中 Top {top_n}", ""]
    if all_jobs:
        lines += job_table(all_jobs[:top_n])
    else:
        lines.append("暂无命中岗位。")

    lines.append("")
    return "\n".join(lines)


def render_readme_block(today: str, new_jobs: list[dict], all_jobs: list[dict], profile: dict) -> str:
    top_n = profile["report"]["readme_top_n"]
    lines = [
        README_START,
        f"### 最新一期：{today}（今日新增 {len(new_jobs)} 条 / 累计命中 {len(all_jobs)} 条）",
        "",
    ]
    if all_jobs:
        lines += job_table(all_jobs[:top_n])
    else:
        lines.append("暂无命中岗位。")
    lines += ["", f"完整报告见 [reports/{today}.md](reports/{today}.md)", README_END]
    return "\n".join(lines)


def update_readme(block: str) -> None:
    content = README_FILE.read_text(encoding="utf-8") if README_FILE.exists() else "# zhaopin\n"
    if README_START in content and README_END in content:
        head = content.split(README_START)[0]
        tail = content.split(README_END, 1)[1]
        content = head + block + tail
    else:
        content = content.rstrip("\n") + "\n\n" + block + "\n"
    README_FILE.write_text(content, encoding="utf-8")


# ---------- 主流程 ----------

def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description="抓取杭州 AI 相关岗位并生成日报")
    parser.add_argument("--dry-run", action="store_true", help="只抓取并打印摘要，不写文件")
    args = parser.parse_args()

    profile = load_json(CONFIG_DIR / "profile.json")
    sources = load_json(CONFIG_DIR / "sources.json")["sources"]

    now = datetime.now(TZ)
    today = now.strftime("%Y-%m-%d")
    run_time = now.strftime("%Y-%m-%d %H:%M")

    store = load_json(JOBS_FILE) if JOBS_FILE.exists() else {"jobs": []}
    known = {job["fingerprint"]: job for job in store.get("jobs", [])}

    source_stats: list[dict] = []
    matched: dict[str, dict] = {}

    for source in sources:
        if not source.get("enabled", True):
            continue
        stat = {"name": source["name"], "status": "✅ 正常", "fetched": 0, "local": 0,
                "matched": 0, "note": ""}
        try:
            jobs = FETCHERS[source["type"]](source)
        except Exception as error:
            stat.update(status="❌ 失败", note=str(error)[:120])
            source_stats.append(stat)
            continue

        local_jobs = [job for job in jobs if in_target_location(job, profile)]
        source_fingerprints: set[str] = set()
        for job in local_jobs:
            scored = evaluate(job, profile)
            if not scored:
                continue
            scored["fingerprint"] = fingerprint(scored)
            source_fingerprints.add(scored["fingerprint"])
            previous = matched.get(scored["fingerprint"])
            if not previous or scored["score"] > previous["score"]:
                matched[scored["fingerprint"]] = scored

        stat.update(fetched=len(jobs), local=len(local_jobs), matched=len(source_fingerprints))
        source_stats.append(stat)

    for fp, job in matched.items():
        old = known.get(fp)
        job["last_seen"] = today
        job["first_seen"] = old["first_seen"] if old else today
        known[fp] = job

    all_jobs = sorted(known.values(), key=lambda item: (-item.get("score", 0), item.get("title", "")))
    new_jobs = sorted(
        (job for job in matched.values() if job["first_seen"] == today),
        key=lambda item: -item.get("score", 0),
    )

    print(f"[{run_time}] 命中 {len(matched)} 个岗位，今日新增 {len(new_jobs)} 个，累计 {len(all_jobs)} 个")
    for stat in source_stats:
        print(f"  - {stat['name']}: {stat['status']} 抓取 {stat['fetched']} / 杭州 {stat['local']} / 命中 {stat['matched']} {stat['note']}")

    if args.dry_run:
        return 0

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    JOBS_FILE.write_text(
        json.dumps({"updated_at": run_time, "jobs": all_jobs}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (REPORT_DIR / f"{today}.md").write_text(
        render_report(today, run_time, source_stats, len(matched), new_jobs, all_jobs, profile),
        encoding="utf-8",
    )
    update_readme(render_readme_block(today, new_jobs, all_jobs, profile))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
