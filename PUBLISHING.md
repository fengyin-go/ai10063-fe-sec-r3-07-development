# S11 模板发布席：从浏览器观察到发布批准的完整流程

本目录在原有「AI 智能合同审查台」脚手架上，新增了一个可运行、可回归、可取证的
**模板发布席（Template Publish Desk）** 子系统，正面解决任务描述的核心缺口：

> 发布席没有按**单份例外许可**回放模板检查。

系统把“模板原文保存 → 真实浏览器 DOM 观察 → 按模板绑定许可 + 该模板当前有效
例外凭据回放 → 撤销/重发冲突处理 → 冻结或部分批准 → 全量批准发布 → 旧成功版
保留可用”建成了一条端到端流程，并用真实 Chromium 的 DOM 策略回归把三个关键
时点的**允许元素、文字、属性、请求**全部固化为证据。

- 发布席页面（原生 DOM，可直接被浏览器自动化驱动）：`frontend/public/publish/index.html`
  - 开发环境地址：<http://127.0.0.1:5173/publish/index.html>
  - Vue 壳内友好入口：<http://127.0.0.1:5173/publish>（自动跳转）
  - 左侧导航新增「📣 模板发布席（S11）」，旧反馈工作台页头也加入口。
- 后端 API 前缀：`/api/publish`（另有 `/api/templates` 别名）。
- 证据目录：`evidence/`（由浏览器回归生成，后端通过 `/publish-evidence/` 与
  `/api/publish/evidence*` 暴露）。
- 一键验收：`bash regression/run_all_checks.sh`（10 个单元测试 + 56 项 API 流程
  断言 + 42 项真实浏览器 DOM 断言，当前全部通过）。

---

## 1. 固定语料（唯一权威正文）

来源：`backend/app/publishing/corpus.py` 的 `CORPUS_HTML`（sha256
`d7b880a1…a04a62`，UTF-8 236 字节），并原样落盘 `evidence/corpus.html`。
语料**只含**任务指定的四类构造：

| 构造 | 原文标记 | 真实 DOM 事实 | 许可覆盖 |
| --- | --- | --- | --- |
| 强调 | `<em>强调文本</em>` | `EM` 元素，textContent=强调文本 | 基础许可 |
| 空段 | `<p></p>` | 空 `P` 元素（childElementCount=0） | 基础许可（允许空元素） |
| 无害未知标记 | `<x-harmless-note data-kind="harmless" title="无害未知标记">无害未知元素</x-harmless-note>` | 自定义未知元素（Chromium 中 `tagName=X-HARMLESS-NOTE`），带 2 个属性 | **仅单份例外凭据** |
| 实体文本 | `A&amp;B、&copy;2026、&#34;引号&#34;` | 源码保留实体；DOM `textContent` 解码为 `A&B、©2026、"引号"` | 基础许可（文本节点） |

模板管理的保存接口**原样存储**字符串，不做转义/清洗；重开读取与导出均返回同一
字节（回归中 Playwright 下载文件与语料逐字节相等）。标签是否合法只在“预览回放 /
发布闸门”阶段对 DOM 树判定。

## 2. 两份同文模板与不同格式许可（冲突现场种子）

`POST /api/publish/reset`（服务启动首次也会自动播种）恢复的标准场景：

| 对象 | ID | 正文 | 许可 |
| --- | --- | --- | --- |
| 同文模板 A · 标准格式许可 | `tpl-same-base` | 固定语料（逐字相同） | `lic-base`：仅 `p/em/strong/br` 且不允许任何属性 |
| 同文模板 B · 单份例外格式许可 | `tpl-same-exc` | 固定语料（逐字相同） | `lic-exc`：基础元素 + 例外作用域 `x-harmless-note[data-kind,title]`，且必须存在**作用于本模板、状态 active、保管人权限有效**的凭据 |
| 语料编辑台 | `tpl-editor` | 固定语料 | `lic-exc`（用于保存/重开/导出保真演示） |

审核人与凭据：

- `rev-old` 周敬之（旧审核人，例外凭据保管人），初始 `active=true`，保管
  `grp-old-0007` / 凭据号 `EXC-S11-0007`（active，作用于 `tpl-same-exc`）。
- `rev-new` 林澈（继任审核人），名下 `grp-new-draft` / `EXC-S11-0009-DRAFT`
  处于 `pending`（“正在重发例外”）；候选 `cand-exc-1` 状态 `awaiting_switch`，
  负责人 `rev-new`，并挂着未闭合剩余记录 `rem-exc-1`（未知标记，任务=重发凭据
  并完成真实 DOM 回放）。
- 旧成功版 `rel-old-success`（`v1.2.0`，2026-11-20 由 `rev-old` 凭当时有效例外
  发布）始终 `availability=available`，可查看、导出（完整同文）、回滚为新候选，
  任何冲突流转都不会删除或停用它。

## 3. 策略模型：按单份许可回放，而不是全局开关

规则引擎有两份**同规则实现**并被回归交叉比对：

- 后端权威闸门：`backend/app/publishing/policy.py`（stdlib `HTMLParser` 构建
  DOM 树，与浏览器一样解码实体）；
- 浏览器真实 DOM 镜像：`frontend/public/publish/policy.js`
  （`window.PublishPolicy`，用 `DOMParser` / 页面 live DOM 执行同一规则表）。

判定输入严格按模板解析：

```
template.license_id ──► license.base_allowed / allowed
license.exception_scope
        +  grants where template_id == 当前模板
           and grant.status == "active"
           and custodian.active == true
        +  profile: full | base_only（规则降级：忽略一切例外附加项）
```

报告包含：`verdict(pass/blocked)`、`rules`（tag→允许属性）、`nodes`
（路径/标签/属性/解码文字/empty/decision/reasons）、`allowed_elements` 与计数、
`allowed_attributes`、`observed_attributes`、`blocked_elements`、`violations`
（`tag_not_allowed` / `attribute_not_allowed` /
`attribute_on_blocked_element` / `ancestor_blocked`）、`text.raw` 与
`text.dom_text`、以及按规则过滤的 `safe_fragment`。

发布铁律：**任何未被当前许可覆盖的元素/属性都会让检查 blocked；全量批准与发布
接口在 blocked 时拒绝生成发布版本。** 前端预览容器只渲染策略允许的 live DOM
（被拦截子树不进入预览），与发布闸门一致。

## 4. 冲突流程与两种处置路径

页面「③ 同文双许可冲突」面板与 API 完整实现并被浏览器回归逐步驱动（证据
`evidence/conflict-flow.json`，17/17 断言）：

1. **撤销旧审核人权限** `POST /api/publish/reviewers/rev-old/revoke`
   → `rev-old.active=false`；其名下 active/pending 凭据被连带置为
   `suspended`（`grp-old-0007`），审计时间线留痕。已撤销审核人再签发凭据返回
   403。
2. **候选回放被拦截** `POST /candidates/cand-exc-1/check`（full）→ blocked，
   `effective_grants=[]`，未知标记与两个属性进入违规。
3. **先批准完全不依赖例外的部分** `POST /candidates/cand-exc-1/approve-partial`
   → 以 `base_only` 规则回放；仅当 base 下被剔除的元素恰好都属于该许可声明的
   例外作用域时才允许；生成 `rel-partial-xxx`（`kind=partial`、
   `scope=exception_independent`，产物只含强调/空段/实体文本）；返回剩余记录
   （负责人林澈 `rev-new`、任务与状态）和**仍可复用的基础真实样本**
   `smp-em-01 / smp-empty-p-02 / smp-entity-04`。
4. **冻结当前候选等待确认** `POST /candidates/{id}/freeze` → `frozen`，锁定
   `frozen_snapshot`（正文 sha、此前状态 `partial_approved`）；
   `resume` 恢复到冻结前状态。
5. **新审核人重发例外** `POST /api/publish/grants/reissue`（或
   `POST /grants` 由 `rev-new` 签发，或激活 `grp-new-draft`）→ 新凭据
   `EXC-S11-0010`（`grp-new-0010`）active，作用域仍为
   `x-harmless-note[data-kind,title]`，旧草稿被 `superseded`；full 回放恢复
   pass。
6. **解除冻结 → 全量批准 → 发布**：`approve` 再次跑当前有效策略，通过后
   `publish` 生成 `rel-new-xxx`（快照记录所用新凭据号），候选 `published`，
   剩余记录全部 `resolved`。
7. **旧成功版继续可用**：`rel-old-success` 始终在版本列表中且可导出（回归下载
   字节 == 语料）；`POST /releases/rel-old-success/rollback` 基于它创建回滚候选
   `cand-rollback-*`，旧版本本身不变。

页面同时提供「▶ 一键跑完整冲突流程（后端编排）」
`POST /api/publish/scenario/conflict-demo`，按上述顺序在服务端重置并执行，返回
每步 trace 与最终状态，便于人工/验收快速观察。

### 谁负责剩余记录、哪些真实样本可复用

- 剩余记录在候选卡下方 `data-testid="remaining-records"` 与 API
  `candidate.remaining_records` 中显示：`rem-exc-1`，负责人 **林澈（rev-new）**，
  任务「重发单份例外凭据并完成真实 DOM 回放」，发布后闭合。
- 真实样本登记在 `state.samples` / `GET /api/publish/samples`，每条带构造、
  许可范围、复用条件、证据包与截图路径、以及按**当前许可**实时计算的
  `usable_under_current_license`：
  - 基础样本（强调/空段/实体）在撤销冲突全程可复用；
  - 未知标记样本 `smp-unknown-03` 本身是有效回归样本，但发布复用以新审核人
    的有效例外为条件（撤销期间 `usable=false`，重发后恢复 `true`）。
- 浏览器回归把 Chromium 实际捕获的 `outerHTML`/属性/截图回传
  `POST /api/publish/samples/register`，清单见 `evidence/samples-reusable.json`。

## 5. 三阶段证据（任务第 4 条）

`regression/run-browser-regression.mjs` 用 Playwright 启动**真实 Chromium 131**
驱动页面，监听全部 `/api/publish` 请求，并在页面内调用 `window.PublishPolicy`
对 `DOMParser` 真实 DOM 取证、与后端报告交叉比对。每阶段证据都包含
**允许元素、文字、属性、请求**四类信息与截图：

| 证据文件 | 阶段 | 关键结论 |
| --- | --- | --- |
| `evidence/01-initial-preview.json` (+`screenshots/01-initial-preview.png`) | 初次预览（tpl-same-exc，full + 旧凭据） | 浏览器与后端均 `pass`；允许 `em×1, p×3, x-harmless-note×1`；属性 `x-harmless-note@data-kind/title` 入证据；DOM 文本含 `A&B、©2026、"引号"`；请求 `POST /templates/tpl-same-exc/check 200`；live DOM 真的含未知元素 |
| `evidence/02-save-reopen.json` (+截图) | 保存 → 整页重载 → 重新打开 → 导出 | 保存请求体与语料全等；重开 textarea/`<pre>` 文本逐字一致；原文视图 `childElementCount=0`、无任何标记子元素（标记以原文显示）；导出下载 236 字节与语料**逐字节相同**，实体写法保留 |
| `evidence/03-rule-degradation.json` (+截图) | 规则降级 `base_only` | 浏览器与后端均 `blocked`、`effective_grants=[]`；允许元素仅剩 `em/p`；`x-harmless-note` 以 `tag_not_allowed` 被拦截且不进入预览 DOM；其 2 个属性记为违规；请求证据留存 |
| `evidence/conflict-flow.json` (+5 张步骤截图) | 撤销/部分批准/冻结/重发/批准/发布/旧版 | 8 个步骤的请求与状态切片、17 项断言全过；旧版导出字节一致、回滚成功；无页面 JS 错误 |
| `evidence/samples-reusable.json` | 真实样本复用清单 | 4 个 Chromium 捕获样本的 outerHTML/截图/当前可用性 |
| `evidence/index.json` / `REGRESSION_REPORT.md` | 索引与报告 | 42/42 浏览器断言通过 |

后端另把每个 `/api/publish*`、`/api/templates*` 请求追加到
`backend/runtime/publish-requests.jsonl`（方法/路径/查询/状态/耗时），并提供
`GET /api/publish/request-log`。

## 6. 接口一览（均在 `/api/publish` 下）

- 元信息：`GET /health`、`GET /state`（含按当前许可计算的样本可用性）、
  `POST /reset`、`POST /scenario/conflict-demo`、`GET /corpus`、`GET /profiles`
- 模板：`GET /templates`、`GET /templates/{id}`、
  `POST /templates/{id}/save`（`{body,actor,note}`，原文保真）、
  `GET /templates/{id}/reopen`、`GET /templates/{id}/export?format=html|txt`
  （附件下载，响应头 `X-Body-Sha256`）、
  `POST /templates/{id}/check`（`{profile:"full|base_only"}`，**按该模板许可
  与作用于它的有效凭据回放**）、`POST /policy/check`（带 `template_id` 的试算）
- 许可/人/凭据：`GET /licenses`、`GET /reviewers`、
  `POST /reviewers/{id}/revoke`、`GET /grants`、`POST /grants`、
  `POST /grants/reissue`、`POST /grants/{gid}/approve`、
  `POST /grants/{gid}/revoke`
- 候选：`GET /candidates`、`POST /candidates`、`GET /candidates/{id}`、
  `POST /candidates/{id}/check|freeze|resume|approve-partial|approve|publish`
- 版本：`GET /releases`、`GET /releases/{id}`、
  `GET /releases/{id}/export`、`POST /releases/{id}/rollback`
- 证据/样本/日志：`GET /samples`、`POST /samples/register`、
  `GET /evidence`、`GET /evidence/{key}`、
  `GET /evidence-file/{name}`、`GET /request-log`
- 别名：`GET /api/templates`、`GET /api/templates/{id}`、
  `GET /api/templates/{id}/export`

业务失败遵循脚手架约定：策略拦截返回 HTTP 200 + `{ok:false,report}`；
状态冲突返回 409、权限错误 403、不存在 404。

## 7. 运行方式

### 一键全量验收（推荐）

```bash
cd /workspace
bash regression/run_all_checks.sh
# 或：make publish-check
```

脚本会在服务未运行时自动用 `backend/.venv` 起 uvicorn（:8000）、用
`frontend` 的 Vite 起前端（:5173），然后依次跑：

1. `regression/test_policy_units.py`（10 个 stdlib 单元测试，临时状态目录）；
2. `regression/api-workflow-check.py`（56 项 HTTP 流程断言）；
3. `regression/run-browser-regression.mjs`（Playwright + 真实 Chromium，
   42 项 DOM/证据断言，重写 `evidence/`）。

只跑部分：`make publish-units` / `make publish-api` / `make publish-browser`；
`SKIP_BROWSER=1 bash regression/run_all_checks.sh` 跳过浏览器。

### 手动启动

```bash
# 后端（工作区 .venv 已含依赖；run.sh 在缺 pip 的 --without-pip 虚拟环境下也能直接启动）
cd /workspace/backend && ./run.sh
# 前端
cd /workspace/frontend && npm run dev
# 浏览器回归（可对已运行的服务）
cd /workspace/regression && node run-browser-regression.mjs
```

### 无 root 环境下的 Chromium 系统库与中文字体

本机为 arm64 Debian 12，最小镜像缺少 Chromium 依赖库与 CJK 字体。已在
`regression/sysroot/` 准备：

- `sysroot/debs/`：用 `apt-get download` 拉取的 50+ 个官方 deb；
- `sysroot/root/`：`dpkg-deb -x` 解压的本地库（nss/nspr/atk/cups/gbm/
  xkbcommon/libXi/wqy 字体等）；
- `run_all_checks.sh` 与回归脚本会自动把
  `sysroot/root/usr/lib/aarch64-linux-gnu` 等加入 `LD_LIBRARY_PATH`，并把
  文泉驿正黑/微米黑 ttc 复制到 `~/.local/share/fonts`（截图中文正常）。
- Chromium 本体由 `npx playwright install chromium` 安装到
  `~/.cache/ms-playwright`（当前版本 chromium-1148 / Chromium 131.0.6778.33，
  已验证可启动并正确解析自定义元素）。

## 8. 需求对照（验收追溯）

| 任务原话要点 | 落地位置 | 验证 |
| --- | --- | --- |
| 发布席没有按单份例外许可回放模板的检查，建立浏览器观察→发布批准流程 | `app/publishing/policy.py` + `router.py` 的 `/templates/{id}/check`；`frontend/public/publish/` 全流程页面；Playwright 驱动 | 42 浏览器断言；`conflict-flow.json` 8 步 |
| 保存含强调、空段、无害未知元素的文字后重开，所有标记以原文显示 | 保存原样存储；重开接口；页面 textarea + `<pre>.textContent`；回归 02 | 字节一致 + `childElementCount=0` |
| 导出仍保留相同文字 | `/templates/{id}/export` 原始字节；回归下载比对 | `02.export.byte_identical=true` |
| 发布端缺少检验真实浏览器 DOM 的策略回归 | `regression/run-browser-regression.mjs` + `public/publish/policy.js`（真实 Chromium/DOMParser/live DOM） | 42/42，且浏览器↔后端结论交叉一致 |
| 初次预览/保存重开/规则降级分别保留允许元素、文字、属性、请求证据 | `evidence/01..03*.json`，每包含 `allowed_elements/allowed_attributes/text_evidence/requests/dom_nodes` + 截图 | 三份 bundle 断言全过 |
| 固定语料只含强调、空段、无害未知标记、实体文本 | `corpus.py` + 单元测试 `test_corpus_contains_exactly_required_constructs` | 单元测试 + 回归 |
| 两份同文模板不同格式许可；一份例外凭据由旧审核人保管 | 种子 `tpl-same-base/lic-base` 与 `tpl-same-exc/lic-exc + grp-old-0007/rev-old` | API 检查 11–13 项 |
| 候选尚待切换时撤销该人权限；新审核人正在重发例外 | `revoke_reviewer` 连带 suspend 凭据；`grp-new-draft pending`；`/grants/reissue` 由 rev-new 签发 | CF1/CF5 + API 检查 7/10 |
| 允许冻结候选等待确认 | `/candidates/{id}/freeze|resume` + 冻结快照 | CF4/CF6 |
| 也可先批准完全不依赖例外的一部分 | `approve-partial` → partial 发布 + base 安全片段 | CF3 + API 检查 9 |
| 必须显示谁负责剩余记录、哪些真实样本仍可复用 | `remaining_records.owner=rev-new 林澈`；`samples` 与 `samples-reusable.json` | CF3 + 样本登记 |
| 任何未被当前许可覆盖的元素均不得发布 | 策略 blocked 闸门；`approve/publish` 拒绝；降级/撤销后实测拦截 | 03、CF2、API 检查 6/7/11 |
| 旧成功版继续可用 | `rel-old-success` 不可变、available、可导出/回滚 | CF9 + API 检查 12 |
| 同一正文两份许可不同，撤销、继任批准与候选发布冲突 | `conflict-flow.json` 完整时序与状态切片；页面流程图步骤 | 17/17 冲突断言 |

## 9. 目录新增/改动清单

```text
workspace/
├── PUBLISHING.md                     # 本文档
├── Makefile                          # 新增 publish-check / publish-units / publish-api / publish-browser
├── README.md                         # 追加 S11 入口说明
├── backend/app/
│   ├── main.py                       # 挂载 /api/publish、别名、请求证据中间件、/publish-evidence 静态目录
│   ├── publishing/
│   │   ├── __init__.py
│   │   ├── corpus.py                # 固定语料唯一来源
│   │   ├── policy.py                # DOM 策略引擎（后端权威）
│   │   ├── store.py                 # JSON 持久化 + 种子冲突场景 + 全部状态流转
│   │   └── router.py                 # /api/publish/* 与 /api/templates 别名
│   └── run.sh                        # 兼容 --without-pip 的 .venv，依赖齐备时直接启动
├── frontend/
│   ├── public/publish/               # 发布席静态页面（Vite public，dev/build 均可用）
│   │   ├── index.html  publish.css  policy.js  app.js
│   ├── src/
│   │   ├── App.vue                   # 导航新增「模板发布席（S11）」
│   │   ├── router/index.ts           # 新增 /publish 路由
│   │   └── views/PublishEntry.vue    # /publish → /publish/index.html
│   └── public/desk/index.html       # 旧工作台页头加入发布席入口
├── regression/                       # 浏览器 DOM 回归 + API/单元验收（独立 package.json）
│   ├── package.json
│   ├── run-browser-regression.mjs   # Playwright 真实 Chromium 回归，产出 evidence/
│   ├── api-workflow-check.py         # 56 项 HTTP 流程断言（纯标准库）
│   ├── test_policy_units.py         # 10 项单元测试
│   ├── run_all_checks.sh             # 一键编排
│   ├── sysroot/                      # 无 root 时的 Chromium 依赖库与字体（deb + 解压树）
│   ├── node_modules/                 # playwright（与前端依赖隔离）
│   └── logs/                         # 本地运行日志
└── evidence/                         # 证据产物（JSON/MD/截图/下载样本/corpus.html）
```

运行期状态（`backend/runtime/`、`*.sqlite3`、`node_modules` 等）已被
`.gitignore` 覆盖；证据目录 `evidence/` 是验收材料，保留在仓库内。
