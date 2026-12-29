# zhaopin

每日自动抓取杭州 AI 相关岗位，生成日报并更新本仓库。

## 它做什么

每天 09:00（Asia/Shanghai）由 GitHub Actions 运行 [scripts/daily_jobs.py](scripts/daily_jobs.py)：

1. 按 [config/sources.json](config/sources.json) 的数据源抓取岗位；
2. 按 [config/profile.json](config/profile.json) 过滤打分：地点必须在杭州，优先上城区和下沙，命中 AI 与技能关键词，经验要求与半年经验匹配；
3. 与 [data/jobs.json](data/jobs.json) 比对去重，生成当日报告 `reports/YYYY-MM-DD.md`；
4. 把结果提交回仓库，并更新文末的「最新一期」。

## 怎么改

- 搜索词、区域、技能、排除词、打分权重：`config/profile.json`
- 数据源、关键词、分页上限：`config/sources.json`
- 本地试跑（不写文件）：`python3 scripts/daily_jobs.py --dry-run`
- 手动触发：GitHub Actions 页面点 Run workflow

## 数据源现状

免登录可用的结构化源目前只有腾讯社招官网公开接口（已内置）。

BOSS 直聘、猎聘、智联招聘、前程无忧、拉勾、牛客均需登录或有反爬，无法在 GitHub Actions 里免登录抓取；阿里、字节、华为、网易的官网接口不可用；Moka 系官网招聘接口返回加密数据。要覆盖这些平台，需要先提供登录态（cookie），再在 `scripts/daily_jobs.py` 的 `FETCHERS` 里新增对应适配器。

## 岗位日报

<!-- JOBS:START -->
### 最新一期：2026-12-29（今日新增 1 条 / 累计命中 1 条）

| 岗位 | 公司/部门 | 地点 | 经验 | 更新 | 分数 | 命中关键词 | 链接 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 腾讯游戏-大模型推理性能优化工程师/专家 | IEG / 公共 | 杭州 | 两年以上工作经验 | 2026年12月02日 | 6 | 大模型 | [查看](http://careers.tencent.com/jobdesc.html?postId=2072330945872183296) |

完整报告见 [reports/2026-12-29.md](reports/2026-12-29.md)
<!-- JOBS:END -->
